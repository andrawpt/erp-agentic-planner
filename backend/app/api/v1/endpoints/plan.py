from fastapi import APIRouter, HTTPException, UploadFile, File, Form, status
from typing import Optional

from app.schemas.plan import GeneratePlanRequest, GeneratePlanResponse
from app.services.planner.orchestrator import planner_orchestrator

router = APIRouter(prefix="/plan", tags=["plan"])


@router.post("/generate", response_model=GeneratePlanResponse)
async def generate_plan_endpoint(request: GeneratePlanRequest):
    try:
        return await planner_orchestrator.generate_plan(request)
    except ValueError as e:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(e))
    except Exception as e:
        raise HTTPException(status_code=status.HTTP_500_INTERNAL_SERVER_ERROR, detail=f"Planning generation failed: {str(e)}")


@router.post("/generate-from-files", response_model=GeneratePlanResponse)
async def generate_plan_from_files_endpoint(
    old_file: UploadFile = File(...),
    new_file: UploadFile = File(...),
    custom_instructions: Optional[str] = Form(None),
):
    try:
        old_content = (await old_file.read()).decode("utf-8")
        new_content = (await new_file.read()).decode("utf-8")

        req = GeneratePlanRequest(
            old_bpmn_xml=old_content,
            new_bpmn_xml=new_content,
            custom_instructions=custom_instructions,
        )
        return await planner_orchestrator.generate_plan(req)
    except UnicodeDecodeError:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="Uploaded files must be valid UTF-8 text")
    except ValueError as e:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(e))
    except Exception as e:
        raise HTTPException(status_code=status.HTTP_500_INTERNAL_SERVER_ERROR, detail=f"Planning generation failed: {str(e)}")

