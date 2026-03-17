from models.campaign import CampaignContact
from models.company import Company
from models.campaign import Campaign
from services.cloud_scheduler import CloudSchedulerService
import os
import json
import io
import pandas as pd
from typing import List, Optional, Dict, Any
from dateutil import parser
import logging
from datetime import datetime, timezone

logger = logging.getLogger(__name__)

def process_csv_file(file_content: bytes, filename: str) -> List[CampaignContact]:
    """Process CSV file and extract contacts"""
    try:
        # Try to read as CSV
        if filename.endswith('.csv'):
            # First, read the CSV to detect columns
            df_temp = pd.read_csv(io.StringIO(file_content.decode('utf-8')), nrows=1)
            
            # Define possible column names for phone number
            phone_columns = ['phone', 'phone_number', 'mobile', 'contact_number', 'number']
            df_columns_lower = [col.lower() for col in df_temp.columns]
            
            # Find phone column
            phone_col_name = None
            for col in phone_columns:
                if col.lower() in df_columns_lower:
                    phone_col_name = df_temp.columns[df_columns_lower.index(col.lower())]
                    break
            
            # Read the CSV again with phone column as string to preserve "+" prefix
            dtype_dict = {}
            if phone_col_name:
                dtype_dict[phone_col_name] = str
            
            df = pd.read_csv(io.StringIO(file_content.decode('utf-8')), dtype=dtype_dict)
        elif filename.endswith(('.xlsx', '.xls')):
            # For Excel files, also read phone columns as string
            df_temp = pd.read_excel(io.BytesIO(file_content), nrows=1)
            
            # Define possible column names for phone number
            phone_columns = ['phone', 'phone_number', 'mobile', 'contact_number', 'number']
            df_columns_lower = [col.lower() for col in df_temp.columns]
            
            # Find phone column
            phone_col_name = None
            for col in phone_columns:
                if col.lower() in df_columns_lower:
                    phone_col_name = df_temp.columns[df_columns_lower.index(col.lower())]
                    break
            
            # Read the Excel file again with phone column as string
            dtype_dict = {}
            if phone_col_name:
                dtype_dict[phone_col_name] = str
            
            df = pd.read_excel(io.BytesIO(file_content), dtype=dtype_dict)
        else:
            raise ValueError("Unsupported file format")
        
        contacts = []
        
        # Define possible column names for name and phone number
        name_columns = ['name', 'full_name', 'customer_name', 'contact_name', 'first_name']
        phone_columns = ['phone', 'phone_number', 'mobile', 'contact_number', 'number']
        email_columns = ['email', 'email_address', 'contact_email']
        
        # Find the actual column names (case insensitive)
        name_col = None
        phone_col = None
        email_col = None
        
        df_columns_lower = [col.lower() for col in df.columns]
        
        for col in name_columns:
            if col.lower() in df_columns_lower:
                name_col = df.columns[df_columns_lower.index(col.lower())]
                break
        
        for col in phone_columns:
            if col.lower() in df_columns_lower:
                phone_col = df.columns[df_columns_lower.index(col.lower())]
                break
        
        for col in email_columns:
            if col.lower() in df_columns_lower:
                email_col = df.columns[df_columns_lower.index(col.lower())]
                break
        
        if not name_col or not phone_col:
            raise ValueError("Could not find name or phone number columns in the file")
        
        # Extract contacts
        for _, row in df.iterrows():
            if pd.notna(row[name_col]) and pd.notna(row[phone_col]):
                # Clean and format phone number while preserving "+" prefix
                phone_number = str(row[phone_col]).strip()
                
                # Ensure phone number starts with "+" if it doesn't already
                if not phone_number.startswith('+') and phone_number.isdigit():
                    # Only add "+" if it's all digits (to avoid adding to already formatted numbers)
                    phone_number = '+' + phone_number
                
                contact = CampaignContact(
                    name=str(row[name_col]).strip(),
                    phone_number=phone_number,
                    email=str(row[email_col]).strip() if email_col and pd.notna(row[email_col]) else None,
                    additional_data={col: str(row[col]) for col in df.columns if col not in [name_col, phone_col, email_col] and pd.notna(row[col])}
                )
                contacts.append(contact)
        
        return contacts
        
    except Exception as e:
        logger.error(f"Error processing file: {str(e)}")
        raise ValueError(f"Error processing file: {str(e)}")

def generate_cron_schedule(frequency: int ) -> str:
    """
    Generate a cron expression from schedule plan
    For now, we'll create a simple schedule that runs every hour during the specified time window
    In the future, this can be made more sophisticated
    """
    
    # Create a cron that runs every hour within the time window
    # Format: minute hour day month day_of_week
    # Run at the start of each hour within the window
    return f"*/{frequency} * * * *"

async def create_campaign_scheduler_job(campaign: Campaign, frequency: int, company: Company) -> bool:
    """Create a Cloud Scheduler job for the campaign"""
    try:
        if not campaign.started_at:
            logger.info(f"No start time for campaign {campaign.id}, skipping scheduler job creation")
            return True
        
        
        deployed_url = os.getenv('DEPLOYED_URL')
        job_secret = os.getenv('X-JOB-SECRET')
        
        if not deployed_url or not job_secret:
            logger.error("DEPLOYED_URL or X-JOB-SECRET environment variables not set")
            return False
        
        scheduler_service = CloudSchedulerService()
        job_name = f"campaign-{campaign.id}"
        endpoint_url = f"{deployed_url}/campaign/run/{campaign.id}"
        
        # Generate cron schedule
        cron_schedule = generate_cron_schedule(frequency)
        
        # Prepare headers
        headers = {
            "X-JOB-SECRET": job_secret,
            "Content-Type": "application/json"
        }
        
        # Create job body with company_id
        body_data = {
            "company_id": campaign.company_id,
            "campaign_id": campaign.id
        }
        
        # Create the scheduled job
        scheduler_service.create_http_job(
            job_name=job_name,
            endpoint_url=endpoint_url,
            schedule=cron_schedule,
            schedule_time=campaign.started_at,
            http_method="POST",
            headers=headers,
            body_data=body_data,
            description=f"Campaign scheduler job for {campaign.name} by {company.name}",
            time_zone=company.timezone
        )
        
        logger.info(f"Created scheduler job for campaign {campaign.id}")
        return True
    except Exception as e:
        logger.error(f"Failed to create scheduler job for campaign {campaign.id}: {str(e)}")
        return False
        # Don't raise the exception - campaign creation should continue even if scheduler fails

async def update_campaign_scheduler_job(campaign_id: str, campaign: Campaign, company: Company, frequency: int = None):
    """Update an existing Cloud Scheduler job for the campaign"""
    try:
        if not campaign.started_at:
            # If no started_at, delete the job if it exists
            await delete_campaign_scheduler_job(campaign_id, company)
            return
        
        
        deployed_url = os.getenv('DEPLOYED_URL')
        job_secret = os.getenv('X-JOB-SECRET')
        
        if not deployed_url or not job_secret:
            logger.error("DEPLOYED_URL or X-JOB-SECRET environment variables not set")
            return
        
        scheduler_service = CloudSchedulerService()
        job_name = f"campaign-{campaign_id}"
        endpoint_url = f"{deployed_url}/campaign/run/{campaign_id}"
        
        # Generate cron schedule - use campaign frequency if available, otherwise default frequency parameter
        campaign_frequency = getattr(campaign, 'frequency', None) or frequency or 5
        cron_schedule = generate_cron_schedule(campaign_frequency)
        
        # Prepare headers
        headers = {
            "X-JOB-SECRET": job_secret,
            "Content-Type": "application/json"
        }
        
        # Update job body with company_id
        body_data = {
            "company_id": campaign.company_id,
            "campaign_id": campaign_id
        }
        
        # Update the scheduled job
        scheduler_service.update_job(
            job_name=job_name,
            endpoint_url=endpoint_url,
            schedule=cron_schedule,
            headers=headers,
            body_data=body_data,
            description=f"Campaign scheduler job for {campaign.name} by {company.name}",
            time_zone=company.timezone
        )
        
        logger.info(f"Updated scheduler job for campaign {campaign_id}")
        
    except Exception as e:
        logger.error(f"Failed to update scheduler job for campaign {campaign_id}: {str(e)}")

async def delete_campaign_scheduler_job(campaign_id: str, company: Company):
    """Delete the Cloud Scheduler job for the campaign"""
    import asyncio
    import functools
    
    try:
        scheduler_service = CloudSchedulerService()
        job_name = f"campaign-{campaign_id}"
        
        # Run the synchronous delete_job in an executor to avoid blocking
        loop = asyncio.get_event_loop()
        await loop.run_in_executor(None, functools.partial(scheduler_service.delete_job, job_name))
        
        logger.info(f"Deleted scheduler job for campaign {campaign_id}")
        
    except Exception as e:
        logger.error(f"Failed to delete scheduler job for campaign {campaign_id}: {str(e)}")
        # Don't raise the exception - campaign deletion should continue even if scheduler fails
