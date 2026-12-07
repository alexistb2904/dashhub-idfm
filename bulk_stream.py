import codecs
import json

MAX_BODY = 128 * 1024 * 1024
MAX_OBJECT = 1024 * 1024
MAX_VALS = 250000
PATH = ("siri", "servicedelivery", "estimatedtimetabledelivery",
        "estimatedjourneyversionframe", "estimatedvehiclejourney")


class StreamJSON:
    def __init__(self, chunks):
        self.chunks = aiter(chunks)
        self.decoder = codecs.getincrementaldecoder("utf-8-sig")()
        self.json = json.JSONDecoder()
        self.buf = ""
        self.pos = self.total = 0
        self.eof = False

    async def fill(self):
        if self.eof:
            return False
        self.buf = self.buf[self.pos:]
        self.pos = 0
        chunk = await anext(self.chunks, None)
        if chunk is None:
            self.eof = True
            self.buf += self.decoder.decode(b"", final=True)
            return bool(self.buf)
        self.total += len(chunk)
        if self.total > MAX_BODY:
            raise ValueError("SIRI feed too large")
        self.buf += self.decoder.decode(chunk)
        return True

    async def peek(self):
        while True:
            while self.pos < len(self.buf):
                c = self.buf[self.pos]
                if c not in " \t\r\n":
                    return c
                self.pos += 1
            if not await self.fill():
                return ""

    async def expect(self, char):
        if await self.peek() != char:
            raise ValueError("Unexpected SIRI JSON token")
        self.pos += 1

    async def value(self):
        await self.peek()
        while True:
            if len(self.buf) - self.pos > MAX_OBJECT:
                raise ValueError("SIRI JSON field too large")
            try:
                value, end = self.json.raw_decode(self.buf, self.pos)
            except json.JSONDecodeError:
                if self.eof or not await self.fill():
                    raise
            else:
                if end == len(self.buf) and not self.eof:
                    await self.fill()
                    continue
                self.pos = end
                return value

    async def walk(self, path, state):
        if not path:
            row = await self.value()
            if isinstance(row, dict):
                state["count"] += 1
                if state["count"] > MAX_VALS:
                    raise ValueError("Too many SIRI journeys")
                yield row
            else:
                raise ValueError("Invalid SIRI journey")
            return
        c = await self.peek()
        if c == "[":
            await self.expect("[")
            if await self.peek() != "]":
                while True:
                    if await self.peek() != "{":
                        raise ValueError("Invalid SIRI collection")
                    async for row in self.walk(path, state):
                        yield row
                    if await self.peek() != ",":
                        break
                    await self.expect(",")
            await self.expect("]")
        elif c == "{":
            await self.expect("{")
            if await self.peek() != "}":
                while True:
                    key = await self.value()
                    if not isinstance(key, str):
                        raise ValueError("Invalid SIRI JSON key")
                    await self.expect(":")
                    name = key.casefold()
                    if name == path[0]:
                        if len(path) == 1:
                            state["found"] = True
                            if await self.peek() == "[":
                                await self.expect("[")
                                if await self.peek() != "]":
                                    while True:
                                        async for row in self.walk((), state):
                                            yield row
                                        if await self.peek() != ",":
                                            break
                                        await self.expect(",")
                                await self.expect("]")
                            else:
                                async for row in self.walk((), state):
                                    yield row
                        else:
                            async for row in self.walk(path[1:], state):
                                yield row
                    else:
                        value = await self.value()
                        if (name == "status" and str(value).casefold() == "false"
                                or name == "errorcondition" and value):
                            raise ValueError("SIRI delivery failed")
                    if await self.peek() != ",":
                        break
                    await self.expect(",")
            await self.expect("}")
        else:
            raise ValueError("Invalid SIRI envelope")


async def journey_stream(chunks):
    reader = StreamJSON(chunks)
    state = {"count": 0, "found": False}
    async for row in reader.walk(PATH, state):
        yield row
    if not state["found"] or await reader.peek():
        raise ValueError("SIRI timetable not found")
