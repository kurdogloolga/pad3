from typing import Annotated

from fastapi import Path
from pydantic import Field

# SQLite stores integers as signed 64-bit values; larger ones are invalid input (422), not a server error.
SQLITE_MAX_INT = 2**63 - 1

BodyId = Annotated[int, Field(gt=0, le=SQLITE_MAX_INT)]
PathId = Annotated[int, Path(gt=0, le=SQLITE_MAX_INT)]
