"""Isolated request/response instrumentation and retry boundaries."""
import hashlib
import io
import json
import os
import unittest
import urllib.error
from unittest.mock import patch, MagicMock

import model_limits
import models
import solve_trace
import retrieval


class TraceWire(unittest.TestCase):
    def setUp(self):
        self.enterContext(patch.dict(os.environ,REDIS_URL=""))
        self.enterContext(patch.object(model_limits,"_local",{}))
        self.cfg=models.Model(model="deepseek-v4.1-flash",name="test",
                              url="https://demo.aliyuncs.com",key="private-token")
        self.send=self.enterContext(patch("models.urllib.request.build_opener")).return_value.open
        self.t=solve_trace.Trace("sid")
        self.addCleanup(self.t.close,"solved","数学","填空题")
        self.callback=MagicMock(solution_schema=models.SOLUTION_SCHEMA,reasoning_effort="minimal")

    @property
    def calls(self):
        return [s for s in self.t.spans if s["name"]=="model_call"]

    def test_stream(self):
        res=self.send.return_value.__enter__.return_value
        res.headers.get_content_type.return_value="text/event-stream"
        res.__iter__.return_value=[
            b'data: {"choices":[{"delta":{"reasoning_content":"hidden-text"}}]}',
            b'data: {"choices":[{"delta":{"content":"ok"},"finish_reason":"stop"}]}',
            b'data: {"choices":[],"usage":{"completion_tokens":46,"completion_tokens_details":{"reasoning_tokens":44}}}',
            b'data: [DONE]']
        answer=models.ask(self.cfg,"system","user",stream=True,on_delta=self.callback)
        self.assertEqual(answer,"ok")
        call=self.calls[0]
        self.assertEqual(call["attrs"]["body"],json.loads(self.send.call_args.args[0].data))
        self.assertEqual(call["attrs"]["usage"]["completion_tokens_details"]["reasoning_tokens"],44)
        self.assertEqual(call["attrs"]["finish_reason"],"stop")
        self.assertEqual(list(call["marks"]),["headers","first_packet","first_reasoning","first_content"])
        self.assertNotIn("hidden-text",repr(self.t.spans))
        self.assertNotIn("private-token",repr(self.t.spans))

    def test_schema_and_rate_fallback(self):
        def failed(status,detail):
            return urllib.error.HTTPError(self.cfg.url,status,"failure",{},io.BytesIO(detail))
        res=self.send.return_value.__enter__.return_value
        res.read.return_value=b'{"choices":[{"message":{"content":"ok"}}]}'
        self.send.side_effect=[failed(429,b""),failed(400,b"stream_options"),failed(422,b"json_schema"),self.send.return_value]
        with patch("model_limits._pause"):
            models.ask(self.cfg,"system","user",stream=True,on_delta=self.callback)
        self.assertEqual(len(self.calls),4)
        for call,sent in zip(self.calls,self.send.call_args_list):
            self.assertEqual(call["attrs"]["body"],json.loads(sent.args[0].data))
            self.assertEqual(call["attrs"]["request_body_bytes"],len(sent.args[0].data))
            self.assertEqual(call["attrs"]["request_body_sha256"],hashlib.sha256(sent.args[0].data).hexdigest())
        self.assertEqual(len({c["attrs"]["attempt_id"] for c in self.calls}),4)
        self.assertEqual(sum(s["name"]=="retry_backoff" for s in self.t.spans),1)

    def test_transport(self):
        self.send.side_effect=TimeoutError()
        with self.assertRaises(models.ModelNetworkError):
            models.ask(self.cfg,"system",[dict(type="image_url",image_url={"url":"data:image/png;base64,YWJj"})])
        self.assertNotIn("YWJj",repr(self.t.spans))
        self.assertEqual(self.calls[0]["attrs"]["body"]["messages"][1]["content"][0]["image_url"]["bytes"],3)
        self.assertEqual(self.calls[0]["attrs"]["error_kind"],"network_timeout")
        def stream():
            yield b'data: {"choices":[]}'
            raise TimeoutError()
        with self.assertRaises(models.ModelInterrupted) as e:
            models.read_deltas(stream())
        self.assertNotIsInstance(e.exception,models.ModelNetworkError)

    def test_embedding(self):
        with patch("retrieval._embedding_client") as factory:
            res=factory.return_value.send.return_value
            res.status_code=200
            res.iter_raw.return_value=[b'{"usage":{"total_tokens":13}}']
            retrieval._embedding_http("https://demo.invalid",b'{"input":["sample"]}',{},2)
        call=self.calls[0]
        self.assertEqual(call["attrs"]["body"]["input"],["sample"])
        self.assertEqual(call["attrs"]["usage"]["total_tokens"],13)
