import os
import asyncio
from pydantic import BaseModel
from google.cloud import firestore
from typing import Type, List, TypeVar, Optional
from google.cloud.firestore_v1 import aggregation

# Firestore client
db = firestore.Client(
    project=os.getenv('GCP_PROJECT_ID'),
    database=os.getenv('FIRESTORE_DATABASE')
)


FIRESTORE_OPERATORS = {
    "==": "==",
    "!=": "!=",
    ">": ">",
    "<": "<",
    ">=": ">=",
    "<=": "<=",
    "array-contains": "array_contains",
    "array-contains-any": "array_contains_any",
    "in": "in",
    "not-in": "not_in",
}

# Generic type for Pydantic models
T = TypeVar("T", bound=BaseModel)
async def get_documents(collection: str, filter: Optional[dict] = None, model: Type[T] = None, limit: int = None, sort_by: str = None, sort_field: str = None, offset: int = 0) -> List[T]:
    try:
        query = db.collection(collection)

        # Apply filtering conditions
        if filter is not None:
            for field, value in filter.items():
                query = query.where(field, "==", value)

        if sort_field:
            direction = firestore.Query.ASCENDING if sort_by == "ASC" else firestore.Query.DESCENDING
            query = query.order_by(field_path=sort_field, direction=direction)

        # Apply limit if provided
        if limit:
            query = query.limit(limit)
        
        if offset > 0:
            query = query.offset(offset)

        docs = await asyncio.to_thread(query.get)  # Fetch data asynchronously

        results = []
        for doc in docs:
            data = doc.to_dict()
            data["id"] = doc.id
            results.append(model(**data))
        return results

    except Exception as e:
        print(f"Error fetching documents: {e}")
        return []
    
async def get_filtered_documents(
    collection: str,
    filters: Optional[List[dict]] = None,
    model: Type[T] = None,
    limit: Optional[int] = None,
    sort_by: Optional[str] = None,
    sort_field: Optional[str] = None,
    offset: int = 0
) -> List[T]:
    try:
        query = db.collection(collection)

        # Apply all filters
        if filters:
            for f in filters:
                field = f["field"]
                op = f["operator"]
                value = f["value"]

                # Map to Firestore operator
                if op in FIRESTORE_OPERATORS:
                    firestore_op = FIRESTORE_OPERATORS[op]
                    query = query.where(field, firestore_op, value)
                else:
                    raise ValueError(f"Unsupported operator: {op}")

        # Apply sorting
        if sort_field:
            direction = firestore.Query.ASCENDING if sort_by == "ASC" else firestore.Query.DESCENDING
            query = query.order_by(sort_field, direction=direction)

        # Apply limit
        if limit:
            query = query.limit(limit)

        # Apply offset
        if offset > 0:
            query = query.offset(offset)

        # Run the query
        docs = await asyncio.to_thread(query.get)

        results = []
        for doc in docs:
            data = doc.to_dict()
            data["id"] = doc.id
            results.append(model(**data))
        return results

    except Exception as e:
        print(f"Error fetching filtered documents: {e}")
        return []

async def get_document( collection: str, field: str, comparator: str, search_value: str, model: Type[T] ) -> Optional[T]:
    try:
        query = db.collection(collection).where(field, comparator, search_value)
        docs = await asyncio.to_thread(query.get)

        if len(docs) == 0:
            return None

        # Map document to Pydantic model
        data = docs[0].to_dict()
        data["id"] = docs[0].id
        return model(**data)

    except Exception as e:
        print(f"Error reading document from {collection}: {e}")
        return None

async def get_document_by_id(collection: str, doc_id: str, model: Type[T]) -> Optional[T]:
    try:
        doc_ref = db.collection(collection).document(doc_id)
        doc = await asyncio.to_thread(doc_ref.get)

        if not doc.exists:
            return None

        data = doc.to_dict()
        data["id"] = doc.id
        return model(**data)

    except Exception as e:
        print(f"Error reading document by ID from {collection}: {e}")
        return None

async def add_document(collection: str, doc_id: str, data: dict) -> bool:
    try:
        doc_ref = db.collection(collection).document(doc_id)
        await asyncio.to_thread(doc_ref.set, data)
        return True

    except Exception as e:
        print(f"Error adding document to {collection}: {e}")
        return False


async def update_document(collection: str, doc_id: str, data: dict) -> bool:
    try:
        doc_ref = db.collection(collection).document(doc_id)
        await asyncio.to_thread(doc_ref.update, data)
        return True

    except Exception as e:
        print(f"Error updating document in {collection}: {e}")
        return False

async def delete_document(collection: str, doc_id: str) -> bool:
    try:
        doc_ref = db.collection(collection).document(doc_id)
        await asyncio.to_thread(doc_ref.delete)
        return True

    except Exception as e:
        print(f"Error deleting document in {collection}: {e}")
        return False

async def count_documents(collection: str, filters: Optional[dict] = None) -> int:
    try:
        query = db.collection(collection)

        if filters:
            for field, value in filters.items():
                query = query.where(field, "==", value)

        count_query = query.count()

        result = await asyncio.to_thread(count_query.get)

        return int(result[0][0].value) if result else 0

    except Exception as e:
        print(f"Error counting documents in {collection}: {e}")
        return 0

async def count_filtered_documents(collection: str, filters: Optional[List[dict]] = None) -> int:
    try:
        query = db.collection(collection)

        # Apply all filters
        if filters:
            for f in filters:
                field = f["field"]
                op = f["operator"]
                value = f["value"]

                # Map to Firestore operator
                if op in FIRESTORE_OPERATORS:
                    firestore_op = FIRESTORE_OPERATORS[op]
                    query = query.where(field, firestore_op, value)
                else:
                    raise ValueError(f"Unsupported operator: {op}")

        count_query = query.count()
        result = await asyncio.to_thread(count_query.get)
        return int(result[0][0].value) if result else 0

    except Exception as e:
        print(f"Error counting filtered documents in {collection}: {e}")
        return 0

async def get_sum_of_documents(collection: str, sum_field: str, filters: List[dict] = None):
    q = db.collection(collection)
    if filters:
        for f in filters:
            field = f["field"]
            op = f["operator"]
            value = f["value"]

            # Map to Firestore operator
            if op in FIRESTORE_OPERATORS:
                firestore_op = FIRESTORE_OPERATORS[op]
                q = q.where(field, firestore_op, value)
            else:
                raise ValueError(f"Unsupported operator: {op}")


    agg = aggregation.AggregationQuery(q)
    agg.sum(sum_field, alias="sum_value")
    result = await asyncio.to_thread(agg.get)
    row = result[0]
    sum_val = next((r.value for r in row if r.alias == "sum_value"), 0)
    return int(sum_val)