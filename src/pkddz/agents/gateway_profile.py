"""agents 层显式私有网关目标；不读取环境或配置文件。"""

from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, SecretStr


class GatewayProfile(BaseModel):
    """只允许主人批准的 origin，密钥不参与 repr 或 JSON 序列化。"""

    model_config = ConfigDict(frozen=True, extra="forbid", hide_input_in_errors=True)
    base_url: Literal["https://www.heilovehei.com"]
    protocol: Literal["responses", "messages", "generateContent"]
    api_key: SecretStr = Field(repr=False, exclude=True)
