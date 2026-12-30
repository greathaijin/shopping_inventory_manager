from typing import Optional, Any, Dict, List
from pydantic import BaseModel, Field
from datetime import datetime

class CategoryBase(BaseModel):
    name: str
    sort_order: int = 0

class CategoryCreate(CategoryBase):
    id: Optional[str] = None

class CategoryResponse(CategoryBase):
    id: str
    created_at: str

class LocationBase(BaseModel):
    name: str
    parent_id: Optional[str] = None
    description: Optional[str] = None

class LocationCreate(LocationBase):
    id: Optional[str] = None

class LocationResponse(LocationBase):
    id: str
    created_at: str

class LocationTreeNode(LocationResponse):
    children: List['LocationTreeNode'] = []

class ItemBase(BaseModel):
    name: str
    category_id: Optional[str] = None
    location_id: Optional[str] = None
    item_type: str = Field(..., pattern='^(consumable|equipment|wishlist)$')
    default_url: Optional[str] = None
    spec: Optional[Dict[str, Any]] = None
    notes: Optional[str] = None

class ItemCreate(ItemBase):
    id: Optional[str] = None

class ItemResponse(ItemBase):
    id: str
    created_at: str
    updated_at: str

class ShoppingListCreate(BaseModel):
    name: str = Field(..., min_length=1, max_length=120)
    id: Optional[str] = None

class ShoppingListResponse(BaseModel):
    id: str
    name: str
    created_at: str

class PurchaseDetails(BaseModel):
    custom_name: Optional[str] = None
    quantity: int = Field(default=1, ge=1)
    list_id: str = 'list_default'
    target_store: Optional[str] = None
    custom_url: Optional[str] = None
    memo: Optional[str] = None

class PurchaseItemBase(PurchaseDetails):
    item_id: Optional[str] = None
    status: str = Field(default='pending', pattern='^(pending|purchased|skipped)$')

class PurchaseItemCreate(PurchaseItemBase):
    id: Optional[str] = None

class PurchaseItemResponse(PurchaseItemBase):
    id: str
    created_at: str
    purchased_at: Optional[str] = None
    # 動線ソート用表示用拡張
    item_name: Optional[str] = None
    default_url: Optional[str] = None
    category_name: Optional[str] = None
    category_sort_order: Optional[int] = None
    category_estimation_source: Optional[str] = None
    category_estimation_confidence: Optional[float] = None
