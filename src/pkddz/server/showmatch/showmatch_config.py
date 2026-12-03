"""server 层显式 showmatch 配置；默认 serve 不开启此入口。"""

from pathlib import Path

from pydantic import StrictBool, ValidationInfo, field_validator

from pkddz.store import showmatch


class ShowmatchConfig(showmatch.ShowModel):
    """只声明可信归档目录，不从 HTTP 接受路径或模型配置。"""

    journal_dir: Path
    enabled: StrictBool = True

    @field_validator("journal_dir")
    @classmethod
    def relative(cls, value: Path, info: ValidationInfo) -> Path:
        """相对目录仅依显式清单基目录解析。"""
        if value.is_absolute():
            return value
        if not isinstance(info.context, dict) or not isinstance(
            info.context.get("base"), Path
        ):
            raise ValueError("Showmatch manifest path context required")
        base = info.context["base"]
        if not isinstance(base, Path):
            raise ValueError("Showmatch manifest path context required")
        return base / value
