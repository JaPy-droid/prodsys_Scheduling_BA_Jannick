from __future__ import annotations
from typing import List, Optional
from pydantic import BaseModel, ConfigDict, field_validator

class JobData(BaseModel):
    """
    A production job: group of products with common release/due date and weight.
    """
    ID: str
    description: str = ""
    product_ids: List[str]        # IDs of products that belong to this job (types or instance-IDs)
    release_time: float           # planned release time in simulation time units
    due_time: float               # due date in simulation time units
    weight: float = 1.0           # priority / penalty weight

    model_config = ConfigDict(
        json_schema_extra={
            "examples": [
                {
                    "ID": "Job_1",
                    "description": "10 housings for customer A",
                    "product_ids": ["ProductType_A"],
                    "release_time": 0.0,
                    "due_time": 480.0,
                    "weight": 2.0,
                }
            ]
        }
    )