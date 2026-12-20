from pipecat.services.qwen.llm import QwenLLMService


class CallQwenService(QwenLLMService):
    """Hold turn text until Qwen's streamed tool choice is known."""

    async def _process_context(self, context):
        self._turn_text = []
        try:
            await super()._process_context(context)
            await self._flush_turn_text()
        finally:
            self._turn_text.clear()

    async def _push_llm_text(self, text):
        self._turn_text.append(text)

    async def _flush_turn_text(self):
        if self._turn_text:
            text = "".join(self._turn_text)
            self._turn_text.clear()
            await super()._push_llm_text(text)

    async def run_function_calls(self, function_calls):
        if any(call.function_name == "end_call" for call in function_calls):
            self._turn_text.clear()
        else:
            await self._flush_turn_text()
        await super().run_function_calls(function_calls)
