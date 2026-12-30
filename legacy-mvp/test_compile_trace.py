"""Verify compiler snapshots against actual serialized requests, offline."""
import io
import json
import os
import unittest
import urllib.error
from unittest.mock import patch

import model_limits
import models
import solve_trace
import tutoring
from test_multi_solution import Multi as _Multi, question, response

run_model=_Multi.run_model
del _Multi


class CompileTrace(unittest.TestCase):
    def setUp(self):
        self.enterContext(patch.dict(os.environ,REDIS_URL=""))
        self.enterContext(patch.object(model_limits,"_local",{}))
        self.t=solve_trace.Trace("test")
        self.addCleanup(self.t.close,"solved","数学","计算题")

    def attrs(self,name):
        return [s["attrs"] for s in self.t.spans if s["name"]==name]

    def check_prompt(self,compiled,system):
        layers=compiled["layers"]
        self.assertEqual([l["id"] for l in layers],["L1","L2","L3","L4","L5"])
        self.assertEqual("\n".join(l["content"] for l in layers if l["content"]),system)
        self.assertEqual([p["name"]+":"+p["version"] for l in layers for p in l["plugins"]],
                         compiled["plugin_versions"])
        for layer in layers:
            for plugin in layer["plugins"]:
                self.assertIn(plugin["content"],layer["content"])

    def test_wire_resends_share_one_compilation(self):
        image="data:image/jpeg;base64,YWJj"
        request=tutoring.compile_request(question(),"解题",image)
        cfg=models.Model(name="mock",model="deepseek-v4.1-flash",key="private-token",url="https://demo.aliyuncs.com")
        send=self.enterContext(patch("models.urllib.request.build_opener")).return_value.open
        res=send.return_value.__enter__.return_value
        res.read.return_value=b'{"choices":[{"message":{"content":"ok"}}]}'
        def failed(status,detail):
            return urllib.error.HTTPError(cfg.url,status,"failure",{},io.BytesIO(detail))
        send.side_effect=[failed(429,b""),failed(400,b"stream_options"),failed(422,b"json_schema"),send.return_value]
        with patch("model_limits._pause"),solve_trace.span("solver_attempt",compile_id=request.compile_id):
            from multi_solution import PartStream
            models.ask(cfg,request.messages[0]["content"],request.messages[1]["content"],
                       stream=True,on_delta=PartStream(question(),[],None,"minimal",[]))
        compiled,=self.attrs("prompt_compile")
        self.assertEqual(len(self.attrs("model_call")),4)
        for call,sent in zip(self.attrs("model_call"),send.call_args_list):
            self.assertEqual(call["compile_id"],compiled["compile_id"])
            self.check_prompt(compiled,json.loads(sent.args[0].data)["messages"][0]["content"])
        self.assertNotIn("YWJj",repr(self.t.spans))
        self.assertNotIn("private-token",repr(self.t.spans))
        with solve_trace.span("model_call",role="coach"):
            pass
        self.assertNotIn("compile_id",self.attrs("model_call")[-1])

    def check_resume(self,multi):
        b=question()
        if not multi:
            b.sub_questions=[]
        def provider(cfg,prompt,payload,stream,on_delta):
            with solve_trace.span("model_call",role="coach",prompt=prompt,payload=payload):
                if on_delta.reasoning_effort=="minimal":
                    on_delta('{"parts":['+json.dumps(response(1))+',' if multi else
                             '{"idea":"代入。","steps":["先求第一项。","未完成')
                    raise models.OutputLimit()
                return json.dumps({"parts":[response(2)]} if multi else response(1))
        result,events,n=run_model(self,provider,b)
        self.assertEqual((result["status"],n),("solved",2))
        compiled=self.attrs("prompt_compile")
        calls=self.attrs("model_call")
        self.assertEqual(len({c["compile_id"] for c in compiled}),2)
        self.assertNotIn("compile_id",repr((events,result)))
        for snapshot,call in zip(compiled,calls,strict=True):
            self.assertEqual(snapshot["compile_id"],call["compile_id"])
            self.check_prompt(snapshot,call["prompt"])
        self.assertIn("remaining_ids" if multi else "已完成步骤",calls[-1]["payload"])
        self.assertNotIn("精简重试",calls[0]["prompt"])
        self.assertIn("精简重试",calls[1]["prompt"])

    def test_multi_resume(self):
        self.check_resume(True)

    def test_single_resume(self):
        self.check_resume(False)
