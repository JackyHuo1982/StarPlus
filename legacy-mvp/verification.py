"""Haystack component used in the PostgreSQL deployment. No model-written code is run."""
import os
os.environ["HAYSTACK_TELEMETRY_ENABLED"]="false"
from haystack import component,Pipeline
from math_checks import check_sync


@component
class MathSandboxVerifier:
    @component.output_types(passed=bool,available=bool)
    def run(self,stem:str,candidate:str|None=None):
        outcome=check_sync(stem,candidate)
        return {"passed":outcome is True,"available":outcome is not None}

    @component.output_types(passed=bool,available=bool)
    async def run_async(self,stem:str,candidate:str|None=None):
        import asyncio
        return await asyncio.to_thread(self.run,stem,candidate)


checker=Pipeline()
checker.add_component("math",MathSandboxVerifier())


def verify_candidate(stem,candidate):
    result=checker.run({"math":{"stem":stem,"candidate":candidate}})["math"]
    return result["passed"] if result["available"] else None


async def check(stem,candidate=None):
    result=await checker.run_async({"math":{"stem":stem,"candidate":candidate}})
    return result["math"]["passed"]
