from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware
from handlers import assistant, auth, blocked_number, company, webhook, phone_number, call, user,  action, file, calendar, action_call, booking, member, folder
from handlers.admin import admin_router
from handlers.billings import billing_router
from handlers.integrations import integrations_router
from handlers.accounts import accounts_router
from handlers.campaign import campaign_router
from config.config import settings

import uvloop
import asyncio

from handlers import member

# Set event loop policy to use uvloop for better concurrency handling
asyncio.set_event_loop_policy(uvloop.EventLoopPolicy())
app = FastAPI()

origins = [
   "*"
]

app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

app.include_router(auth.router, prefix='/auth', tags=['Authentication'])
app.include_router(assistant.router, prefix='/assistant', tags=['Assistant'])
app.include_router(company.router, prefix='/company', tags=['Company'])
app.include_router(campaign_router, prefix='/campaign', tags=['Campaign'])
app.include_router(blocked_number.router, prefix='/company/block-number', tags=['Block Number'])
app.include_router(webhook.router, prefix='/webhook', tags=['Webhooks'])
app.include_router(phone_number.router, prefix='/phone_number', tags=['Phone Number'])
app.include_router(call.router, prefix='/call', tags=['Call'])
app.include_router(user.router, prefix='/user', tags=['Users'])
app.include_router(billing_router, prefix='/billings', tags=['Billings'])
app.include_router(action.router, prefix='/action', tags=['Action'])
app.include_router(admin_router, prefix='/admin', tags=['Admin'])
app.include_router(file.router, prefix='/file', tags=['File'])
app.include_router(calendar.router, prefix='/calendar', tags=['Calendar'])
app.include_router(action_call.router, prefix='/actionCall', tags=['Action Call'])
app.include_router(booking.router, prefix='/booking', tags=['Booking'])
app.include_router(member.router, prefix='/member', tags=['Member'])
app.include_router(folder.router, prefix='/folder', tags=['Folder'])
app.include_router(integrations_router, prefix='/integrations', tags=['Integrations'])
app.include_router(accounts_router, prefix="/accounts", tags=['Accounts'])

@app.get("/")
def root():
    return {"message": "Welcome to the app"}