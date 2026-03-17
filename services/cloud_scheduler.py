from google.cloud import scheduler_v1
from google.cloud.scheduler_v1.types import Job, HttpTarget
from google.protobuf import duration_pb2
import json
import logging
import os
from datetime import datetime
from typing import Dict, Any, Optional

logger = logging.getLogger(__name__)


class CloudSchedulerService:
    def __init__(self):
        self.client = scheduler_v1.CloudSchedulerClient()
        self.project_id = os.getenv('GCP_PROJECT_ID')
        self.location_id = "us-west2"
        
        if not self.project_id:
            raise ValueError("GOOGLE_CLOUD_PROJECT_ID or GCP_PROJECT environment variable must be set")
        
        self.parent = f"projects/{self.project_id}/locations/{self.location_id}"

    def create_http_job(
        self,
        job_name: str,
        endpoint_url: str,
        schedule: str,
        schedule_time: Optional[str] = None,
        http_method: str = "POST",
        headers: Optional[Dict[str, str]] = None,
        body_data: Optional[Dict[str, Any]] = None,
        description: str = "",
        time_zone: str = "UTC"
    ) -> Job:
        """
        Create an HTTP job in Cloud Scheduler
        
        Args:
            job_name: Name of the job (should be unique)
            endpoint_url: The HTTP endpoint to call
            schedule: Cron expression for scheduling
            schedule_time: Optional specific time to start the schedule
            http_method: HTTP method (GET, POST, etc.)
            headers: Optional HTTP headers
            body_data: Optional request body data
            description: Job description
            time_zone: Time zone for the schedule
        
        Returns:
            Created Job object
        """
        try:
            # Prepare HTTP target
            http_target = HttpTarget()
            http_target.uri = endpoint_url
            http_target.http_method = http_method.upper()
            
            # Add headers if provided
            if headers:
                http_target.headers = headers
            
            # Add body if provided
            if body_data:
                http_target.body = json.dumps(body_data).encode('utf-8')
            
            # Create job configuration
            job = Job()
            job.name = f"{self.parent}/jobs/{job_name}"
            job.description = description
            job.schedule = schedule
            job.time_zone = time_zone
            job.http_target = http_target
            if schedule_time:
                job.schedule_time = schedule_time
            
            # Set retry configuration
            job.retry_config.retry_count = 3
            job.retry_config.max_retry_duration = duration_pb2.Duration(seconds=600)
            job.retry_config.min_backoff_duration = duration_pb2.Duration(seconds=5)
            job.retry_config.max_backoff_duration = duration_pb2.Duration(seconds=300)
            
            # Create the job
            request = scheduler_v1.CreateJobRequest(
                parent=self.parent,
                job=job
            )
            
            response = self.client.create_job(request=request)
            logger.info(f"Created Cloud Scheduler job: {job_name}")
            return response
            
        except Exception as e:
            logger.error(f"Failed to create Cloud Scheduler job {job_name}: {str(e)}")
            raise

    def update_job(
        self,
        job_name: str,
        endpoint_url: str,
        schedule: str,
        headers: Optional[Dict[str, str]] = None,
        body_data: Optional[Dict[str, Any]] = None,
        description: str = "",
        time_zone: str = "UTC"
    ) -> Job:
        """
        Update an existing HTTP job in Cloud Scheduler
        
        Args:
            job_name: Name of the job to update
            endpoint_url: The HTTP endpoint to call
            schedule: Cron expression for scheduling
            headers: Optional HTTP headers
            body_data: Optional request body data
            description: Job description
            time_zone: Time zone for the schedule
        
        Returns:
            Updated Job object
        """
        try:
            # Get the existing job first
            job_path = f"{self.parent}/jobs/{job_name}"
            
            try:
                existing_job = self.client.get_job(name=job_path)
            except Exception:
                # If job doesn't exist, create it instead
                logger.info(f"Job {job_name} doesn't exist, creating new job")
                return self.create_http_job(
                    job_name=job_name,
                    endpoint_url=endpoint_url,
                    schedule=schedule,
                    headers=headers,
                    body_data=body_data,
                    description=description,
                    time_zone=time_zone
                )
            
            # Update HTTP target
            http_target = HttpTarget()
            http_target.uri = endpoint_url
            http_target.http_method = HttpTarget.HttpMethod.POST
            
            # Add headers if provided
            if headers:
                http_target.headers = headers
            
            # Add body if provided
            if body_data:
                http_target.body = json.dumps(body_data).encode('utf-8')
            
            # Update job configuration
            existing_job.description = description
            existing_job.schedule = schedule
            existing_job.time_zone = time_zone
            existing_job.http_target = http_target
            
            # Update the job
            request = scheduler_v1.UpdateJobRequest(job=existing_job)
            response = self.client.update_job(request=request)
            logger.info(f"Updated Cloud Scheduler job: {job_name}")
            return response
            
        except Exception as e:
            logger.error(f"Failed to update Cloud Scheduler job {job_name}: {str(e)}")
            raise

    def delete_job(self, job_name: str) -> None:
        """
        Delete a Cloud Scheduler job
        
        Args:
            job_name: Name of the job to delete
        """
        try:
            job_path = f"{self.parent}/jobs/{job_name}"
            
            request = scheduler_v1.DeleteJobRequest(name=job_path)
            self.client.delete_job(request=request)
            logger.info(f"Deleted Cloud Scheduler job: {job_name}")
            
        except Exception as e:
            logger.error(f"Failed to delete Cloud Scheduler job {job_name}: {str(e)}")
            raise

    def get_job(self, job_name: str) -> Job:
        """
        Get a Cloud Scheduler job
        
        Args:
            job_name: Name of the job to retrieve
        
        Returns:
            Job object
        """
        try:
            job_path = f"{self.parent}/jobs/{job_name}"
            return self.client.get_job(name=job_path)
        except Exception as e:
            logger.error(f"Failed to get Cloud Scheduler job {job_name}: {str(e)}")
            raise

    def list_jobs(self) -> list:
        """
        List all Cloud Scheduler jobs in the project/location
        
        Returns:
            List of Job objects
        """
        try:
            request = scheduler_v1.ListJobsRequest(parent=self.parent)
            page_result = self.client.list_jobs(request=request)
            return list(page_result)
        except Exception as e:
            logger.error(f"Failed to list Cloud Scheduler jobs: {str(e)}")
            raise

    def pause_job(self, job_name: str) -> Job:
        """
        Pause a Cloud Scheduler job
        
        Args:
            job_name: Name of the job to pause
        
        Returns:
            Paused Job object
        """
        try:
            job_path = f"{self.parent}/jobs/{job_name}"
            request = scheduler_v1.PauseJobRequest(name=job_path)
            response = self.client.pause_job(request=request)
            logger.info(f"Paused Cloud Scheduler job: {job_name}")
            return response
        except Exception as e:
            logger.error(f"Failed to pause Cloud Scheduler job {job_name}: {str(e)}")
            raise

    def resume_job(self, job_name: str) -> Job:
        """
        Resume a paused Cloud Scheduler job
        
        Args:
            job_name: Name of the job to resume
        
        Returns:
            Resumed Job object
        """
        try:
            job_path = f"{self.parent}/jobs/{job_name}"
            request = scheduler_v1.ResumeJobRequest(name=job_path)
            response = self.client.resume_job(request=request)
            logger.info(f"Resumed Cloud Scheduler job: {job_name}")
            return response
        except Exception as e:
            logger.error(f"Failed to resume Cloud Scheduler job {job_name}: {str(e)}")
            raise
