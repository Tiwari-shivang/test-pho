import logging
import uuid
from datetime import datetime
from fastapi import APIRouter, status, Request, Depends, HTTPException, Path
from fastapi.responses import JSONResponse
from models.folder import Folder, CreateFolder, UpdateFolder, CloneFolder
from models.company import Company
from models.response import APIResponse
from fastapi.encoders import jsonable_encoder
from typing import List
from middleware.auth import jwt_required, verification_required
from services.firestore_service import (
    get_documents,
    get_document_by_id,
    add_document,
    update_document,
    delete_document
)
from config.config import settings
from config.default import DEFAULT_FOLDER 

logger = logging.getLogger(__name__)

router = APIRouter()


@router.post("", status_code=status.HTTP_201_CREATED)
@verification_required
async def create_folder_handler(request: Request, folder: CreateFolder):
    try:
        if not folder.name:
            return JSONResponse(
                status_code=status.HTTP_400_BAD_REQUEST,
                content=jsonable_encoder(APIResponse(success=False, message="Folder name is required."))
            )

        if not request.company_id:
            return JSONResponse(
                status_code=status.HTTP_400_BAD_REQUEST,
                content=jsonable_encoder(APIResponse(success=False, message="Company ID is required."))
            )

        company = await get_document_by_id(settings.COMPANY_COLLECTION, request.company_id, Company)
        if not company:
            return JSONResponse(
                status_code=status.HTTP_404_NOT_FOUND,
                content=jsonable_encoder(APIResponse(success=False, message="Company not found"))
            )
        
        existing_folder = await get_documents(
            collection=settings.FOLDER_COLLECTION,
            filter={"company_id": request.company_id, "name": folder.name},
            model=Folder
        )

        if len(existing_folder) > 0:
            return JSONResponse(
                status_code=status.HTTP_409_CONFLICT,
                content=jsonable_encoder(APIResponse(success=False, message="Folder with this name already exists"))
            )

        folder = Folder(
            id=str(uuid.uuid4()),
            name=folder.name,
            company_id=request.company_id,
            is_default=False,
            properties=folder.properties,
            created_at=datetime.now(),
            updated_at=datetime.now()
        )
        
        data = folder.model_dump(exclude={"id"})
        success = await add_document(settings.FOLDER_COLLECTION, folder.id, data)

        if not success:
            raise HTTPException(
                status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
                detail="Failed to store folder in database"
            )

        return JSONResponse(
            status_code=status.HTTP_201_CREATED,
            content=jsonable_encoder(APIResponse(success=True, data=folder.model_dump()))
        )
    except Exception as e:
        logger.error(f"Error creating folder: {str(e)}")
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail="Failed creating folder"
        )


@router.get("", response_model=List[Folder])
@jwt_required
async def get_folders(request: Request, page: int = 1, page_size: int = 10):
    try:
        filter_dict = {"company_id": request.company_id}
        folders = await get_documents(
            collection=settings.FOLDER_COLLECTION,
            filter=filter_dict,
            model=Folder,
            limit=page_size,
            offset=(page - 1) * page_size
        )
        
        return JSONResponse(
            status_code=status.HTTP_200_OK,
            content=jsonable_encoder(APIResponse(success=True, data={"folders": folders}))
        )
    except Exception as e:
        logger.error(f"Error retrieving folders: {str(e)}")
        return JSONResponse(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            content=jsonable_encoder(APIResponse(success=False, message="Failed getting folders"))
        )

@router.get("/{folder_id}")
@jwt_required
async def get_folder_by_id(request: Request, folder_id: str = Path(...)):
    try:
        folder = await get_document_by_id(settings.FOLDER_COLLECTION, folder_id, Folder)
        
        if not folder:
            return JSONResponse(
                status_code=status.HTTP_404_NOT_FOUND,
                content=jsonable_encoder(APIResponse(success=False, message="Folder not found"))
            )
        
        # Check if the folder belongs to the requesting company
        folder_data = await get_document_by_id(settings.FOLDER_COLLECTION, folder_id, dict)
        if folder_data and folder_data.get("company_id") != request.company_id:
            return JSONResponse(
                status_code=status.HTTP_403_FORBIDDEN,
                content=jsonable_encoder(APIResponse(success=False, message="Not authorized to access this folder"))
            )
        
        return JSONResponse(
            status_code=status.HTTP_200_OK,
            content=jsonable_encoder(APIResponse(success=True, data=folder.model_dump()))
        )
    except Exception as e:
        logger.error(f"Error retrieving folder: {str(e)}")
        return JSONResponse(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            content=jsonable_encoder(APIResponse(success=False, message="Failed getting folder"))
        )


@router.put("/{folder_id}")
@jwt_required
async def update_folder(request: Request, updated_folder: UpdateFolder, folder_id: str = Path(...)):
    try:
        existing_folder = await get_document_by_id(settings.FOLDER_COLLECTION, folder_id, Folder)
        if not existing_folder:
            return JSONResponse(
                status_code=status.HTTP_404_NOT_FOUND,
                content=jsonable_encoder(APIResponse(success=False, message="Folder not found"))
            )
        
        if existing_folder.company_id != request.company_id:
            return JSONResponse(
                status_code=status.HTTP_403_FORBIDDEN,
                content=APIResponse(success=False, message="Unauthorized access", data = {})
            )
        
        if updated_folder.name and updated_folder.name.lower() != existing_folder.name.lower() and not existing_folder.is_default:
            existing_folder_with_name = await get_documents(
                collection=settings.FOLDER_COLLECTION,
                filter={"company_id": request.company_id, "name": updated_folder.name.lower()},
                model=Folder
            )
            if len(existing_folder_with_name) > 0:
                return JSONResponse(
                    status_code=status.HTTP_409_CONFLICT,
                    content=jsonable_encoder(APIResponse(success=False, message="Folder with this name already exists"))
                )
        
        properties_dict = None
        if existing_folder.is_default:
            if updated_folder.properties:
                # Ensure default properties are preserved
                default_properties = DEFAULT_FOLDER["properties"]
                merged_properties = {**updated_folder.properties}
                
                # Add back any default properties that might have been removed
                for key, value in default_properties.items():
                    merged_properties[key] = value
                
                # Update the properties with merged result
                updated_folder.properties = merged_properties
        else:
            if updated_folder.properties:
                properties_dict = {
                    key: schema.model_dump() if hasattr(schema, 'model_dump') else schema
                    for key, schema in updated_folder.properties.items()
                }
        
        # Only include fields that are not None
        update_data = {"updated_at": datetime.now()}
        if updated_folder.name is not None and not existing_folder.is_default:
            update_data["name"] = updated_folder.name
        if updated_folder.properties is not None:
            update_data["properties"] = properties_dict
        
        success = await update_document(settings.FOLDER_COLLECTION, folder_id, update_data)
        
        if not success:
            return JSONResponse(
                status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
                content=jsonable_encoder(APIResponse(success=False, message="Failed to update folder"))
            )
        
        return JSONResponse(
            status_code=status.HTTP_200_OK,
            content=jsonable_encoder(APIResponse(success=True, message="Folder Updated Successfully."))
        )
    except Exception as e:
        logger.error(f"Error updating folder: {str(e)}")
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail=f"Failed to update folder: {str(e)}"
        )
    
@router.put("/{folder_id}/clone", response_model=APIResponse)
@jwt_required
async def clone_folder(request: Request, payload: CloneFolder, folder_id: str = Path(...)):
    try:
        existing_folder = await get_document_by_id(settings.FOLDER_COLLECTION, folder_id, Folder)
        if not existing_folder:
            return JSONResponse(
                status_code=status.HTTP_404_NOT_FOUND,
                content=jsonable_encoder(APIResponse(success=False, message="Folder not found"))
            )
        
        if existing_folder.company_id != request.company_id:
            return JSONResponse(
                status_code=status.HTTP_403_FORBIDDEN,
                content=APIResponse(success=False, message="Unauthorized access", data = {})
            )
        
        if payload.name is not None:
            existing_folder_with_same_name = await get_documents(
                collection=settings.FOLDER_COLLECTION,
                filter={"company_id": request.company_id, "name": payload.name},
                model=Folder
            )
            if len(existing_folder_with_same_name) > 0:
                return JSONResponse(
                    status_code=status.HTTP_409_CONFLICT,
                    content=jsonable_encoder(APIResponse(success=False, message="Folder with this name already exists"))
                )
        
        # Create a new folder with the same properties
        new_folder = Folder(
            id=str(uuid.uuid4()),
            name=payload.name if payload.name else f"{existing_folder.name} - Copy",
            is_default=False,
            company_id=request.company_id,
            properties=existing_folder.properties,
            created_at=datetime.now(),
            updated_at=datetime.now()
        )

        data = new_folder.model_dump()
        success = await add_document(settings.FOLDER_COLLECTION, new_folder.id, data)
        
        if not success:
            return JSONResponse(
                status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
                content=jsonable_encoder(APIResponse(success=False, message="Failed to clone folder"))
            )
        
        return JSONResponse(
            status_code=status.HTTP_200_OK,
            content=jsonable_encoder(APIResponse(success=True, message="Folder cloned successfully", data=new_folder.model_dump())) 
        )
    except Exception as e:
        logger.error(f"Error cloning folder: {str(e)}")
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail=f"Failed to clone folder: {str(e)}"
        )

@router.delete("/{folder_id}", status_code=status.HTTP_204_NO_CONTENT)
@jwt_required
async def delete_folder(request: Request, folder_id: str = Path(...)):
    try:
        existing_folder = await get_document_by_id(settings.FOLDER_COLLECTION, folder_id, Folder)
        if not existing_folder:
            return JSONResponse(
                status_code=status.HTTP_404_NOT_FOUND,
                content=jsonable_encoder(APIResponse(success=False, message="Folder not found"))
            )
        
        # Check authorization
        folder_data = await get_document_by_id(settings.FOLDER_COLLECTION, folder_id, Folder)
        if folder_data and folder_data.company_id != request.company_id:
            return JSONResponse(
                status_code=status.HTTP_403_FORBIDDEN,
                content=jsonable_encoder(APIResponse(success=False, message="Not authorized to delete this folder"))
            )
        
        if existing_folder.is_default:
            return JSONResponse(
                status_code=status.HTTP_403_FORBIDDEN,
                content=jsonable_encoder(APIResponse(success=False, message="Default folder cannot be deleted"))
            )
        
        success = await delete_document(settings.FOLDER_COLLECTION, folder_id)
        if not success:
            return JSONResponse(
                status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
                content=APIResponse(success=False, message="Failed to delete folder")
            )
        
        return JSONResponse(
            status_code=status.HTTP_200_OK,
            content=jsonable_encoder(APIResponse(success=True, message="Successfully deleted folder."))
        )
    except Exception as e:
        logger.error(f"Error deleting folder: {str(e)}")
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail=f"Failed to delete folder: {str(e)}"
        )
