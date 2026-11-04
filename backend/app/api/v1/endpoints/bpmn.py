import os
from fastapi import APIRouter, HTTPException, UploadFile, File, status
from pydantic import BaseModel
from typing import Dict, Any, List

from app.schemas.bpmn import BPMNModel, BPMNDelta, BPMNDiffRequest
from app.services.bpmn import parse_bpmn, diff_bpmn, delta_to_spec_format

router = APIRouter(prefix="/bpmn", tags=["bpmn"])


class BPMNParseRequest(BaseModel):
    xml_content: str


@router.post("/parse", response_model=BPMNModel)
async def parse_bpmn_endpoint(request: BPMNParseRequest):
    try:
        return parse_bpmn(request.xml_content)
    except ValueError as e:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(e))
    except Exception as e:
        raise HTTPException(status_code=status.HTTP_500_INTERNAL_SERVER_ERROR, detail=f"Failed to parse BPMN: {str(e)}")


@router.post("/diff", response_model=BPMNDelta)
async def diff_bpmn_endpoint(request: BPMNDiffRequest):
    try:
        return diff_bpmn(request.old_bpmn_xml, request.new_bpmn_xml)
    except ValueError as e:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(e))
    except Exception as e:
        raise HTTPException(status_code=status.HTTP_500_INTERNAL_SERVER_ERROR, detail=f"Failed to diff BPMN: {str(e)}")


@router.post("/diff-files", response_model=Dict[str, Any])
async def diff_bpmn_files_endpoint(
    old_file: UploadFile = File(...),
    new_file: UploadFile = File(...),
):
    try:
        old_content = (await old_file.read()).decode("utf-8")
        new_content = (await new_file.read()).decode("utf-8")

        delta = diff_bpmn(old_content, new_content)
        return {
            "delta": delta.model_dump(),
            "spec_format": delta_to_spec_format(delta),
        }
    except UnicodeDecodeError:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="Uploaded files must be UTF-8 encoded text/xml")
    except ValueError as e:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(e))
    except Exception as e:
        raise HTTPException(status_code=status.HTTP_500_INTERNAL_SERVER_ERROR, detail=f"Failed to diff BPMN files: {str(e)}")


@router.get("/samples", response_model=List[Dict[str, str]])
async def list_sample_scenarios():
    return [
        {
            "id": "p2p",
            "title": "Procure-to-Pay (P2P): Budget Authorization Shift (>50M)",
            "description": "Baseline purchase workflow vs high-value budget authorization threshold.",
        },
        {
            "id": "o2c",
            "title": "Order-to-Cash (O2C): Customer Credit Limit Verification",
            "description": "Baseline sales workflow vs pre-delivery customer credit check gateway.",
        },
    ]


@router.get("/samples/{sample_id}", response_model=Dict[str, str])
async def get_sample_by_id(sample_id: str):
    base_path = os.path.abspath(os.path.join(os.path.dirname(__file__), "../../../../samples"))

    mapping = {
        "p2p": {
            "title": "Procure-to-Pay (P2P): Budget Authorization Shift (>50M)",
            "description": "Baseline purchase workflow vs high-value budget authorization threshold.",
            "old_file": "p2p_baseline.bpmn",
            "new_file": "p2p_with_budget_approval.bpmn",
        },
        "o2c": {
            "title": "Order-to-Cash (O2C): Customer Credit Limit Verification",
            "description": "Baseline sales workflow vs pre-delivery customer credit check gateway.",
            "old_file": "o2c_baseline.bpmn",
            "new_file": "o2c_with_credit_check.bpmn",
        },
    }

    if sample_id not in mapping:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=f"Sample '{sample_id}' not found. Available: {list(mapping.keys())}")

    info = mapping[sample_id]
    old_path = os.path.join(base_path, info["old_file"])
    new_path = os.path.join(base_path, info["new_file"])

    old_xml = ""
    new_xml = ""

    if os.path.isfile(old_path):
        with open(old_path, "r", encoding="utf-8") as f:
            old_xml = f.read()

    if os.path.isfile(new_path):
        with open(new_path, "r", encoding="utf-8") as f:
            new_xml = f.read()

    return {
        "id": sample_id,
        "title": info["title"],
        "description": info["description"],
        "old_xml": old_xml,
        "new_xml": new_xml,
    }
