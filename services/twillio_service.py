import os
import logging
from twilio.rest import Client

logger = logging.getLogger(__name__)

ACCOUNT_SID = os.getenv("TWILIO_ACCOUNT_SID")
AUTH_TOKEN = os.getenv("TWILIO_AUTH_TOKEN")
client = Client(ACCOUNT_SID, AUTH_TOKEN)

def twilio_list_available_numbers(country: str = "US" , area_code: int = None, locality: str = None, limit: int = 5 ):
    """
    List available local phone numbers from Twilio.
    """
    try:
        filters = {"limit": limit}
        if area_code:
            filters["area_code"] = area_code
        if locality:
            filters["in_locality"] = locality

        try:
            # Get resource first then list
            local_resource = client.available_phone_numbers(country).local
            available_numbers = local_resource.list(**filters)
        except Exception as e:
            return {"error": f"Error fetching available numbers: {str(e)}"}

        # Fetch pricing info
        try:
            pricing_info = client.pricing.phone_numbers.countries(country).fetch()
            local_prices = pricing_info.phone_number_prices
            local_price = None
            currency = pricing_info.price_unit

            for item in local_prices:
                if item['number_type'] == 'local':
                    local_price = item['current_price']
                    break
        except Exception as e:
            local_price = None
            currency = None

        return [
            {
                "friendly_name": n.friendly_name,
                "phone_number": n.phone_number,
                "region": n.region,
                "locality": n.locality,
                "capabilities": n.capabilities,
                "monthly_price": local_price,
                "currency": currency
            }
            for n in available_numbers
        ]
    except Exception as e:
        logger.error("Error fetching available numbers:", str(e))
        return {"error": str(e), "success": False}

def twilio_buy_phone_number(phone_number: str, voice_url: str = None, sms_url: str = None):
    """
    Purchase a phone number.
    """
    try:
        kwargs = {"phone_number": phone_number}
        if voice_url:
            kwargs["voice_url"] = voice_url
        if sms_url:
            kwargs["sms_url"] = sms_url

        
        number = client.incoming_phone_numbers.create(**kwargs)
        return {
            "message": "Phone number purchased successfully",
            "phone_number": number.phone_number,
            "sid": number.sid,
            "success": True
        }
    except Exception as e:
        return {"error": str(e), "success": False}
    
def twilio_update_voice_url(phone_sid: str, voice_url: str = None, sms_url: str = None):
    """
    Update the voice_url and/or sms_url of a purchased Twilio phone number.

    Args:
        phone_sid (str): The SID of the phone number to update.
        voice_url (str, optional): New voice URL to set.
        sms_url (str, optional): New SMS URL to set.

    Returns:
        dict: Response indicating success or failure.
    """
    try:
        kwargs = {}
        if voice_url:
            kwargs["voice_url"] = voice_url
        if sms_url:
            kwargs["sms_url"] = sms_url

        if not kwargs:
            return {"error": "No update fields provided", "success": False}

        number = client.incoming_phone_numbers(phone_sid).update(**kwargs)

        return {
            "message": "Phone number updated successfully",
            "phone_number": number.phone_number,
            "sid": number.sid,
            "success": True
        }
    except Exception as e:
        return {"error": str(e), "success": False}
    
def twilio_get_phone_number(phone_number: str, twilio_sid: str = None, twilio_auth_token: str = None):
        """
        Retrieves details for a specific phone number.
        Returns a dictionary containing phone number details if found, else None.
        """
        try:
            if twilio_auth_token is None or twilio_sid is None:
                phone_numbers = client.incoming_phone_numbers.list(phone_number=phone_number)
            else:
                twilio_client = Client(twilio_sid, twilio_auth_token)
                phone_numbers = twilio_client.incoming_phone_numbers.list(phone_number=phone_number)

            if phone_numbers:
                number = phone_numbers[0]
                return {
                    "sid": number.sid,
                    "phone_number": number.phone_number,
                    "friendly_name": number.friendly_name,
                    "date_created": number.date_created,
                    "date_updated": number.date_updated,
                    "success": True
                }
            return {"success": False}
        except Exception as e:
            return {"error": str(e), "success": False}

def twilio_sent_message(to: str, from_: str, body: str):
    """
    Send a message using Twilio.
    """
    try:
        message = client.messages.create(
            to=to,
            from_=from_,
            body=body
        )
        return {
            "message": "Message sent successfully",
            "sid": message.sid,
            "success": True
        }
    except Exception as e:
        logger.error(f"Error sending message: {str(e)}")
        return {"error": str(e), "success": False}
    
def twilio_delete_phone_number(phone_number: str):
    """
    Delete a phone number.
    """
    try:
        message = client.incoming_phone_numbers(phone_number).delete()
        logger.info(f"Phone number deleted: {message}")
        return {"success": True}
    except Exception as e:
        logger.error(f"Error deleting phone number: {str(e)}")
        return {"error": str(e), "success": False}