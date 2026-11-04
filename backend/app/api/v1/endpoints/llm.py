from fastapi import APIRouter, HTTPException, status
from app.schemas.llm import LLMPromptRequest, LLMPromptResponse, LLMInfoResponse
from app.services.llm_service import llm_service

router = APIRouter(prefix="/llm", tags=["llm"])


@router.get("/info", response_model=LLMInfoResponse)
async def get_llm_info():
    return llm_service.get_info()


@router.post(
    "/test",
    response_model=LLMPromptResponse,
    summary="Test LLM invocation",
    description="Send a test prompt to verify that the configured LLM loads and responds properly.",
)
async def test_llm_invocation(request: LLMPromptRequest):
    try:
        response = await llm_service.generate_response(request)
        return response
    except ValueError as e:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=str(e),
        )
    except ImportError as e:
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail=str(e),
        )
    except Exception as e:
        raise HTTPException(
            status_code=status.HTTP_502_BAD_GATEWAY,
            detail=f"Failed to communicate with LLM provider: {str(e)}",
        )
