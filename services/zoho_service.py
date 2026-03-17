import os
import requests
import logging
from datetime import datetime, timedelta
from typing import Dict, List, Optional, Any
from urllib.parse import urlencode
import json

logger = logging.getLogger(__name__)

class ZohoService:
    def __init__(self, access_token: str, refresh_token: str, domain: str, account_id: Optional[str] = None):
        self.account_id = account_id
        self.access_token = access_token
        self.refresh_token = refresh_token
        self.domain = domain
        self.ZOHO_CLIENT_ID = os.getenv('ZOHO_CLIENT_ID')
        self.ZOHO_CLIENT_SECRET = os.getenv('ZOHO_CLIENT_SECRET')
        self.ZOHO_REDIRECT_URI = os.getenv('ZOHO_REDIRECT_URI')
        # US domain URLs
        self.base_url = f"https://www.zohoapis.{domain}"
        self.accounts_url = f"https://accounts.zoho.{domain}"
        
        # Test token validity on initialization
        if not self._is_token_valid():
            self.refresh_access_token()

    def _is_token_valid(self) -> bool:
        """Check if the current access token is valid."""
        try:
            response = requests.get(
                f"{self.base_url}/crm/v3/users?type=CurrentUser",
                headers={"Authorization": f"Zoho-oauthtoken {self.access_token}"},
                timeout=10
            )
            return response.status_code == 200
        except Exception as e:
            logger.error(f"Error checking token validity: {e}")
            return False

    def refresh_access_token(self) -> bool:
        """Refresh the access token using the refresh token."""
        try:
            payload = {
                "refresh_token": self.refresh_token,
                "client_id": self.ZOHO_CLIENT_ID,
                "client_secret": self.ZOHO_CLIENT_SECRET,
                "grant_type": "refresh_token"
            }
            
            response = requests.post(
                f"{self.accounts_url}/oauth/v2/token",
                data=payload,
                timeout=10
            )
            
            logger.info(f"Token refresh response: {response.status_code} - {response.text}")
            
            if response.status_code == 200:
                token_data = response.json()
                self.access_token = token_data.get("access_token")
                if self.account_id:
                    try:
                        import asyncio
                        from services.firestore_service import update_document
                        from config.config import settings
                        coro = update_document(
                            settings.CONNECTED_ZOHO_ACCOUNTS_COLLECTION,
                            self.account_id,
                            {"access_token": self.access_token, "updated_at": datetime.utcnow().isoformat()}
                        )
                        loop = asyncio.get_event_loop()
                        if loop.is_running():
                            loop.create_task(coro)   # fire-and-forget inside async context
                        else:
                            loop.run_until_complete(coro)
                        logger.info(f"Persisted refreshed Zoho token for account {self.account_id}")
                    except Exception as e:
                        logger.error(f"Failed to persist refreshed token: {e}")
                return True
            else:
                logger.error(f"Failed to refresh token: {response.status_code} - {response.text}")
                return False
        except Exception as e:
            logger.error(f"Error refreshing token: {e}")
            return False

    def _make_request(self, method: str, endpoint: str, data: Optional[Dict] = None, params: Optional[Dict] = None) -> Dict:
        """Make a request to Zoho API with error handling."""
        url = f"{self.base_url}{endpoint}"
        headers = {
            "Authorization": f"Zoho-oauthtoken {self.access_token}",
            "Content-Type": "application/json"
        }
        
        try:
            response = requests.request(
                method=method,
                url=url,
                headers=headers,
                json=data,
                params=params,
                timeout=30
            )
            
            if response.status_code == 401:
                # Token expired, try to refresh
                if self.refresh_access_token():
                    headers["Authorization"] = f"Zoho-oauthtoken {self.access_token}"
                    response = requests.request(
                        method=method,
                        url=url,
                        headers=headers,
                        json=data,
                        params=params,
                        timeout=30
                    )
            
            response.raise_for_status()
            return response.json()
            
        except requests.exceptions.RequestException as e:
            logger.error(f"Zoho API request failed: {e}")
            raise

    def _make_request_with_auth(self, method: str, endpoint: str, data: Optional[Dict] = None, params: Optional[Dict] = None) -> Dict:
        """Make a request to Zoho API with error handling."""
        url = f"{self.base_url}{endpoint}"
        headers = {
            "Authorization": f"Zoho-oauthtoken {self.access_token}",
            "Content-Type": "application/json"
        }

        try:
            response = requests.request(
                method=method,
                url=url,
                headers=headers,
                json=data,  
                params=params,
                timeout=30
            )
            
            response.raise_for_status()
            return response.json()  
        except Exception as e:
            logger.error(f"Zoho API request failed: {e}")
            raise

    # CRM Operations
    def get_organization_info(self) -> Dict:
        """Get organization information."""
        return self._make_request("GET", "/crm/v3/org")

    def list_modules(self) -> List[Dict]:
        """List all available modules in CRM."""
        response = self._make_request("GET", "/crm/v3/settings/modules")
        return response.get("modules", [])

    def get_records(self, module: str, page: int = 1, per_page: int = 200, fields: Optional[List[str]] = None) -> Dict:
        """Get records from a specific module."""
        params = {
            "page": page,
            "per_page": per_page
        }
        if fields:
            params["fields"] = ",".join(fields)
        
        return self._make_request_with_auth("GET", f"/crm/v3/{module}", params=params)

    def get_record(self, module: str, record_id: str) -> Dict:
        """Get a specific record by ID."""
        return self._make_request("GET", f"/crm/v3/{module}/{record_id}")

    def create_record(self, module: str, data: Dict) -> Dict:
        """Create a new record in the specified module."""
        return self._make_request("POST", f"/crm/v3/{module}", data={"data": [data]})

    def update_record(self, module: str, record_id: str, data: Dict) -> Dict:
        """Update an existing record."""
        return self._make_request("PUT", f"/crm/v3/{module}/{record_id}", data={"data": [data]})

    def delete_record(self, module: str, record_id: str) -> Dict:
        """Delete a record."""
        return self._make_request("DELETE", f"/crm/v3/{module}/{record_id}")

    def search_records(self, module: str, criteria: str, page: int = 1, per_page: int = 200) -> Dict:
        """Search records in a module."""
        params = {
            "criteria": criteria,
            "page": page,
            "per_page": per_page
        }
        return self._make_request("GET", f"/crm/v3/{module}/search", params=params)

    # Contacts specific methods
    def get_contacts(self, page: int = 1, per_page: int = 200) -> Dict:
        """Get all contacts."""
        return self.get_records("Contacts", page, per_page)

    def create_contact(self, first_name: str, last_name: str, email: str, phone: Optional[str] = None, **kwargs) -> Dict:
        """Create a new contact."""
        contact_data = {
            "First_Name": first_name,
            "Last_Name": last_name,
            "Email": email,
        }
        if phone:
            contact_data["Phone"] = phone
        
        contact_data.update(kwargs)
        return self.create_record("Contacts", contact_data)

    def update_contact(self, contact_id: str, **kwargs) -> Dict:
        """Update an existing contact."""
        return self.update_record("Contacts", contact_id, kwargs)

    def get_contact_by_email(self, email: str) -> Optional[Dict]:
        """Get contact by email address."""
        try:
            response = self.search_records("Contacts", f"(Email:equals:{email})")
            contacts = response.get("data", [])
            return contacts[0] if contacts else None
        except Exception as e:
            logger.error(f"Error searching contact by email: {e}")
            return None

    # Leads specific methods
    def get_leads(self, page: int = 1, per_page: int = 200) -> Dict:
        """Get all leads."""
        return self.get_records("Leads", page, per_page, fields=["First_Name", "Last_Name", "Email", "Company", "Phone", "Description"])

    def create_lead(self, first_name: str, last_name: str, email: str, company: str, phone: Optional[str] = None, description: Optional[str] = None, **kwargs) -> Dict:
        """Create a new lead."""
        lead_data = {
            "First_Name": first_name,
            "Last_Name": last_name,
            "Email": email,
            "Company": company,
            "Description": description if description else ""
        }
        if phone:
            lead_data["Phone"] = phone
        
        lead_data.update(kwargs)
        return self.create_record("Leads", lead_data)

    def update_lead(self, lead_id: str, **kwargs) -> Dict:
        """Update an existing lead."""
        return self.update_record("Leads", lead_id, kwargs)

    def get_lead_by_email(self, email: str) -> Optional[Dict]:
        """Get existing lead by email (for duplicate check)."""
        try:
            if not email or not str(email).strip():
                return None
            response = self.search_records("Leads", f"(Email:equals:{email})", per_page=1)
            leads = response.get("data", [])
            return leads[0] if leads else None
        except Exception as e:
            logger.error(f"Error searching lead by email: {e}")
            return None

    def get_lead_by_phone(self, phone: str) -> Optional[Dict]:
        """Get existing lead by phone (for duplicate check). Accepts normalized +digits or raw."""
        try:
            if not phone or not str(phone).strip():
                return None
            phone_str = str(phone).strip()
            digits = "".join(c for c in phone_str if c.isdigit())
            if not digits:
                return None
            search_with_plus = "+" + digits
            response = self.search_records("Leads", f"(Phone:equals:{search_with_plus})", per_page=1)
            leads = response.get("data", [])
            if leads:
                return leads[0]
            response = self.search_records("Leads", f"(Phone:equals:{digits})", per_page=1)
            leads = response.get("data", [])
            return leads[0] if leads else None
        except Exception as e:
            logger.error(f"Error searching lead by phone: {e}")
            return None

    def convert_lead(self, lead_id: str, contact_data: Optional[Dict] = None, account_data: Optional[Dict] = None, deal_data: Optional[Dict] = None) -> Dict:
        """Convert a lead to contact, account, and/or deal."""
        convert_data = {"data": [{"id": lead_id}]}
        
        if contact_data:
            convert_data["data"][0]["overwrite"] = True
            convert_data["data"][0]["Contacts"] = contact_data
        
        if account_data:
            convert_data["data"][0]["Accounts"] = account_data
            
        if deal_data:
            convert_data["data"][0]["Deals"] = deal_data
            
        return self._make_request("POST", f"/crm/v3/Leads/{lead_id}/actions/convert", data=convert_data)

    # Accounts specific methods
    def get_accounts(self, page: int = 1, per_page: int = 200) -> Dict:
        """Get all accounts."""
        return self.get_records("Accounts", page, per_page)

    def create_account(self, account_name: str, phone: Optional[str] = None, website: Optional[str] = None, **kwargs) -> Dict:
        """Create a new account."""
        account_data = {
            "Account_Name": account_name
        }
        if phone:
            account_data["Phone"] = phone
        if website:
            account_data["Website"] = website
        
        account_data.update(kwargs)
        return self.create_record("Accounts", account_data)

    def update_account(self, account_id: str, **kwargs) -> Dict:
        """Update an existing account."""
        return self.update_record("Accounts", account_id, kwargs)

    # Deals specific methods
    def get_deals(self, page: int = 1, per_page: int = 200) -> Dict:
        """Get all deals."""
        return self.get_records("Deals", page, per_page)

    def create_deal(self, deal_name: str, stage: str, amount: float, closing_date: str, **kwargs) -> Dict:
        """Create a new deal."""
        deal_data = {
            "Deal_Name": deal_name,
            "Stage": stage,
            "Amount": amount,
            "Closing_Date": closing_date
        }
        deal_data.update(kwargs)
        return self.create_record("Deals", deal_data)

    def update_deal(self, deal_id: str, **kwargs) -> Dict:
        """Update an existing deal."""
        return self.update_record("Deals", deal_id, kwargs)

    def update_deal_stage(self, deal_id: str, stage: str) -> Dict:
        """Update deal stage."""
        return self.update_record("Deals", deal_id, {"Stage": stage})

    # Utility methods
    def get_fields(self, module: str) -> List[Dict]:
        """Get field information for a module."""
        response = self._make_request("GET", f"/crm/v3/settings/fields", params={"module": module})
        return response.get("fields", [])

    def get_users(self) -> List[Dict]:
        """Get all users in the organization."""
        response = self._make_request("GET", "/crm/v3/users")
        return response.get("users", [])

    def get_current_user(self) -> Dict:
        """Get current user information."""
        response = self._make_request("GET", "/crm/v3/users", params={"type": "CurrentUser"})
        users = response.get("users", [])
        return users[0] if users else {}

    # Bulk operations
    def create_records_bulk(self, module: str, records: List[Dict]) -> Dict:
        """Create multiple records at once."""
        return self._make_request("POST", f"/crm/v3/{module}", data={"data": records})

    def update_records_bulk(self, module: str, records: List[Dict]) -> Dict:
        """Update multiple records at once."""
        return self._make_request("PUT", f"/crm/v3/{module}", data={"data": records})

    def delete_records_bulk(self, module: str, record_ids: List[str]) -> Dict:
        """Delete multiple records at once."""
        return self._make_request("DELETE", f"/crm/v3/{module}", params={"ids": ",".join(record_ids)})

    def upsert_records(self, module: str, records: List[Dict], duplicate_check_fields: List[str] = None) -> Dict:
        """Insert or update records based on duplicate check fields."""
        data = {"data": records}
        if duplicate_check_fields:
            data["duplicate_check_fields"] = duplicate_check_fields
        return self._make_request("POST", f"/crm/v3/{module}/upsert", data=data)

    # File and attachment operations
    def upload_file(self, file_path: str, module: str, record_id: str) -> Dict:
        """Upload a file/attachment to a record."""
        # Note: This would need to be implemented with multipart/form-data
        # For now, returning a placeholder
        return {"message": "File upload functionality needs multipart implementation"}

    def get_attachments(self, module: str, record_id: str) -> Dict:
        """Get all attachments for a record."""
        return self._make_request("GET", f"/crm/v3/{module}/{record_id}/Attachments")

    # Mass operations
    def mass_update(self, module: str, cvid: str, update_data: Dict) -> Dict:
        """Mass update records in a custom view."""
        return self._make_request("POST", f"/crm/v3/{module}/actions/mass_update", 
                                 data={"data": [update_data], "cvid": cvid})

    def mass_delete(self, module: str, record_ids: List[str]) -> Dict:
        """Mass delete records."""
        return self._make_request("POST", f"/crm/v3/{module}/actions/mass_delete", 
                                 data={"data": record_ids})

class ZohoCRMService(ZohoService):
    """Specialized service for Zoho CRM operations."""
    
    def __init__(self, access_token: str, refresh_token: str, domain: str):
        super().__init__(access_token, refresh_token, domain)
        self.service_type = "crm" 