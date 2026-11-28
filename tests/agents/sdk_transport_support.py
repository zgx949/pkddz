"""T21 transport 所有权的可观察假传输；全部请求截获，不连接供应商。"""

import httpx2


class TrackedTransport(httpx2.MockTransport):
    """仅增加关闭计数；保留官方 MockTransport 的请求处理行为。"""

    def __init__(self, handler):
        """不持有真实连接，只记录显式 close 调用。"""
        super().__init__(handler)
        self.is_closed = False
        self.close_count = 0

    async def aclose(self):
        """区分关闭包装和关闭借用 inner，便于顺序重绑断言。"""
        self.close_count += 1
        self.is_closed = True
        await super().aclose()
