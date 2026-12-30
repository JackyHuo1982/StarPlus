"""Keep the single SSE snapshot writer alive independently of readers."""
import asyncio
from .sse_hub import parse_last_event_id

active={}

class Live:
    def __init__(self,key,hub,producer,registry):
        self.frames=[]
        self.wake=asyncio.Event()
        self.done=False
        self.key=key
        active[key]=self
        self.producer=asyncio.create_task(producer())
        registry.track_task(key,self.producer)
        self.writer=asyncio.create_task(self.pump(hub))

    async def pump(self,hub):
        try:
            async for frame in hub.iter_sse_frames():
                self.frames.append(frame)
                self.wake.set()
                self.wake=asyncio.Event()
        finally:
            self.done=True
            self.wake.set()
            active.pop(self.key,None)

    async def read(self,last=None):
        _,_,seq=parse_last_event_id(last)
        pos=0
        while True:
            while pos<len(self.frames):
                frame=self.frames[pos]
                pos+=1
                if seq and frame.startswith("id:") and parse_last_event_id(frame.splitlines()[0][3:].strip())[2]<=seq:
                    continue
                yield frame
            if self.done:return
            await self.wake.wait()
