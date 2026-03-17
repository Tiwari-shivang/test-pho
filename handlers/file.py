import os
import uuid
import logging
import mimetypes
from datetime import datetime, timezone
from fastapi import APIRouter, Security, UploadFile, File as FastAPIFile, Request, Query, status
from fastapi.responses import JSONResponse
from fastapi.encoders import jsonable_encoder
from pydantic import BaseModel

from middleware.auth import jwt_required, verification_required, check_permission
from middleware.user_auth import get_current_user
from models.file import File
from models.response import APIResponse
from models.user import User
from models.company import Company
from services.vapi_service import vapi_upload_file, vapi_update_file, vapi_delete_file, vapi_get_file
from services.firestore_service import add_document, get_documents, get_document_by_id, update_document, delete_document
from config.config import settings

router = APIRouter()
logger = logging.getLogger(__name__)

# Supported MIME types by VAPI
SUPPORTED_MIME_TYPES = {
    'text/markdown', 'application/pdf', 'text/plain', 'text/csv',
    'text/tab-separated-values', 'text/x-log', 'text/javascript',
    'text/css', 'text/html', 'text/xml', 'application/xml',
    'application/json', 'application/x-yaml', 'text/yaml',
    'application/msword',
    'application/vnd.openxmlformats-officedocument.wordprocessingml.document',
    'application/typescript', 'text/typescript'
}

class FileUpdateRequest(BaseModel):
    name: str

@router.post("/upload")
@jwt_required
@check_permission("manage_files")
async def upload_file(
    request: Request, 
    file: UploadFile,
    current_user: User = Security(get_current_user)
):
    try:
        company_id = request.state.company_id
        
        # Detect MIME type from file extension
        content_type, _ = mimetypes.guess_type(file.filename)
        if not content_type:
            content_type = 'application/octet-stream'
            
        # Validate MIME type
        if content_type not in SUPPORTED_MIME_TYPES:
            return JSONResponse(
                status_code=status.HTTP_400_BAD_REQUEST,
                content=jsonable_encoder(APIResponse(
                    success=False,
                    message=f"Unsupported file type: {content_type}. Supported types: {', '.join(SUPPORTED_MIME_TYPES)}"
                ))
            )

        company = await get_document_by_id(settings.COMPANY_COLLECTION, company_id, Company)
        if not company:
            return JSONResponse(
                status_code=status.HTTP_404_NOT_FOUND,
                content=jsonable_encoder(APIResponse(success=False, message="Company not found"))
            )
        
        if not company.vapi_private_key:
            return JSONResponse(
                status_code=status.HTTP_400_BAD_REQUEST,
                content=jsonable_encoder(APIResponse(success=False, message="Configuration Missing"))
            )
            
        vapi_file = await vapi_upload_file(company.vapi_private_key, file)
        if not vapi_file:
            return JSONResponse(
                status_code=status.HTTP_400_BAD_REQUEST,
                content=jsonable_encoder(APIResponse(success=False, message="Failed to upload file to VAPI"))
            )
        file_id = str(uuid.uuid4())
        now = datetime.now(timezone.utc)
        file_doc = File(
            id=vapi_file.get("id", file_id),
            name=vapi_file.get("name", file.filename),
            object=vapi_file.get("object", "file"),
            status=vapi_file.get("status", "uploaded"),
            original_name=file.filename,
            bytes=vapi_file.get("bytes", 0),
            purpose=vapi_file.get("purpose", "knowledge"),
            mimetype=file.content_type,
            key=vapi_file.get("key", "") or "",
            path=vapi_file.get("path", ""),
            bucket=vapi_file.get("bucket", ""),
            url=vapi_file.get("url", ""),
            created_at=now,
            updated_at=now,
            metadata=vapi_file.get("metadata", {}) or {},
            company_id=company_id
        )
        data = file_doc.model_dump()
        success = await add_document(settings.FILE_COLLECTION, vapi_file.get("id", file_id), data)
        if not success:
            return JSONResponse(
                status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
                content=jsonable_encoder(APIResponse(success=False, message="Failed to store file in database"))
            )
        return JSONResponse(
            status_code=status.HTTP_201_CREATED,
            content=jsonable_encoder(APIResponse(success=True, data=file_doc.model_dump()))
        )
    except Exception as e:
        logger.error(f"Error uploading file: {e}")
        return JSONResponse(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            content=jsonable_encoder(APIResponse(success=False, message="Failed to upload file"))
        )

@router.put("/{file_id}")
@jwt_required
@check_permission("manage_files")
async def update_file(request: Request, file_id: str, data: FileUpdateRequest):
    try:
        file_doc = await get_document_by_id(settings.FILE_COLLECTION, file_id, File)
        if not file_doc:
            return JSONResponse(
                status_code=status.HTTP_404_NOT_FOUND,
                content=jsonable_encoder(APIResponse(success=False, message="File not found"))
            )
        
        company = await get_document_by_id(settings.COMPANY_COLLECTION, request.state.company_id, Company)
        if not company:
            return JSONResponse(
                status_code=status.HTTP_404_NOT_FOUND,
                content=jsonable_encoder(APIResponse(success=False, message="Company not found"))
            )
        
        if not company.vapi_private_key:
            return JSONResponse(
                status_code=status.HTTP_400_BAD_REQUEST,
                content=jsonable_encoder(APIResponse(success=False, message="Configuration Missing"))
            )
        vapi_private_key = company.vapi_private_key
        updated = await vapi_update_file(vapi_private_key, file_id, name=data.name)
        if not updated:
            return JSONResponse(
                status_code=status.HTTP_400_BAD_REQUEST,
                content=jsonable_encoder(APIResponse(success=False, message="Failed to update file in VAPI"))
            )
        file_doc.name = data.name
        file_doc.updated_at = datetime.now(timezone.utc)
        success = await update_document(settings.FILE_COLLECTION, file_id, file_doc.model_dump())
        if not success:
            return JSONResponse(
                status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
                content=jsonable_encoder(APIResponse(success=False, message="Failed to update file in database"))
            )
        return JSONResponse(
            status_code=status.HTTP_200_OK,
            content=jsonable_encoder(APIResponse(success=True, data=file_doc.model_dump()))
        )
    except Exception as e:
        logger.error(f"Error updating file: {e}")
        return JSONResponse(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            content=jsonable_encoder(APIResponse(success=False, message="Failed to update file"))
        )

@router.get("/list")
@jwt_required
@check_permission("manage_files")
async def list_files(
    request: Request, 
    page: int = Query(default=1), 
    page_size: int = Query(default=100), 
    sort_field: str = Query(default="created_at"), 
    sort_by: str = Query(default="DESC"),
    current_user: User = Security(get_current_user)
):
    try:
        company_id = request.state.company_id
        filters = {"company_id": company_id}

        if page_size < 0 or page < 0:
            return JSONResponse(
                status_code=status.HTTP_400_BAD_REQUEST,
                content=jsonable_encoder(APIResponse(success=False, message="Invalid page or page size"))
            )
        
        company = await get_document_by_id(settings.COMPANY_COLLECTION, company_id, Company)
        if not company:
            return JSONResponse(
                status_code=status.HTTP_404_NOT_FOUND,
                content=jsonable_encoder(APIResponse(success=False, message="Company not found"))
            )
        
        if not company.vapi_private_key:
            return JSONResponse(
                status_code=status.HTTP_400_BAD_REQUEST,
                content=jsonable_encoder(APIResponse(success=False, message="Configuration Missing"))
            )
        
        limit = page_size
        offset = (page - 1) * page_size
        files = await get_documents(settings.FILE_COLLECTION, filters, File, limit, sort_by, sort_field, offset)
        for file in files:
            if file.status == "done": 
                continue
            file_data = await vapi_get_file(company.vapi_private_key, file.id)
            file.status = file_data.status

            update_file = await update_document(settings.FILE_COLLECTION, file.id, {"status": file_data.status})
            if not update_file:
                logger.error(f"Error updating file status: {file.id}")

        return JSONResponse(
            status_code=status.HTTP_200_OK,
            content=jsonable_encoder(APIResponse(success=True, data={"files": files}))
        )
    except Exception as e:
        logger.error(f"Error listing files: {e}")
        return JSONResponse(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            content=jsonable_encoder(APIResponse(success=False, message="Failed to list files"))
        )
    
@router.get("/{file_id}")
@jwt_required
@check_permission("manage_files")
async def get_file(request: Request, file_id: str):
    try:
        file_doc = await get_document_by_id(settings.FILE_COLLECTION, file_id, File)
        if not file_doc:
            return JSONResponse(
                status_code=status.HTTP_404_NOT_FOUND,
                content=jsonable_encoder(APIResponse(success=False, message="File not found"))
            )
        
        if file_doc.company_id != request.company_id:
            return JSONResponse(
                status_code=status.HTTP_403_FORBIDDEN,
                content=jsonable_encoder(APIResponse(success=False, message="File not found"))
            )
        return JSONResponse(
            status_code=status.HTTP_200_OK,
            content=jsonable_encoder(APIResponse(success=True, data=file_doc.model_dump()))
        )
    except Exception as e:
        logger.error(f"Error getting file: {e}")
        return JSONResponse(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            content=jsonable_encoder(APIResponse(success=False, message="Failed to get file"))
        )


@router.delete("/{file_id}")
@jwt_required
@check_permission("manage_files")
async def delete_file(request: Request, file_id: str):
    try:
        file_doc = await get_document_by_id(settings.FILE_COLLECTION, file_id, File)
        if not file_doc:
            return JSONResponse(
                status_code=status.HTTP_404_NOT_FOUND,
                content=jsonable_encoder(APIResponse(success=False, message="File not found"))
            )
        
        company_id = request.state.company_id
        if file_doc.company_id != company_id:
            return JSONResponse(
                status_code=status.HTTP_403_FORBIDDEN,
                content=jsonable_encoder(APIResponse(success=False, message="File not found"))
            )
        
        company = await get_document_by_id(settings.COMPANY_COLLECTION, company_id, Company)
        if not company:
            return JSONResponse(
                status_code=status.HTTP_404_NOT_FOUND,
                content=jsonable_encoder(APIResponse(success=False, message="Company not found"))
            )
        
        if not company.vapi_private_key:
            return JSONResponse(
                status_code=status.HTTP_400_BAD_REQUEST,
                content=jsonable_encoder(APIResponse(success=False, message="Configuration Missing"))
            )
        vapi_private_key = company.vapi_private_key
        deleted = await vapi_delete_file(vapi_private_key, file_id)
        if not deleted:
            return JSONResponse(
                status_code=status.HTTP_400_BAD_REQUEST,
                content=jsonable_encoder(APIResponse(success=False, message="Failed to delete file in VAPI"))
            )
        success = await delete_document(settings.FILE_COLLECTION, file_id)
        if not success:
            return JSONResponse(
                status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
                content=jsonable_encoder(APIResponse(success=False, message="Failed to delete file in database"))
            )
        return JSONResponse(
            status_code=status.HTTP_200_OK,
            content=jsonable_encoder(APIResponse(success=True, message="File deleted successfully"))
        )
    except Exception as e:
        logger.error(f"Error deleting file: {e}")
        return JSONResponse(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            content=jsonable_encoder(APIResponse(success=False, message="Failed to delete file"))
        )