from app.models.assurance import (
    CompletionEvidence,
    IncidentCorrelation,
    RootCauseAnalysis,
    Technician,
    TechnicianAssignment,
    TroubleTicket,
    WorkOrder,
)
from app.models.ai_settings import AiSettings
from app.models.analytics import AnalyticsReport
from app.models.attributes import (
    AttributeConstraintRule,
    ProductAttributeDefinition,
    ProductAttributeValue,
)
from app.models.auth import User, UserRole
from app.models.catalog import (
    BundleCompatibilityRule,
    BundleEligibilityRule,
    PricePlan,
    ProductOffering,
    ProductSpecification,
)
from app.models.accounts import ServiceAccount
from app.models.bim import BimInterface, BimJob
from app.models.c360 import C360Layout, DataConnector
from app.models.approval import (
    ApprovalChainInstance,
    ApprovalChainTemplate,
    ApprovalChainTier,
    ApprovalStepInstance,
)
from app.models.crm import (
    FeasibilityResult,
    Lead,
    LeadStatus,
    Opportunity,
    OpportunityConfig,
    Party,
    PartyProfile,
    Quote,
    QuoteItem,
    QuotePriceOverride,
    QuotePurchaseOrder,
    TerritoryRule,
)
from app.models.custom_fields import CustomFieldDefinition, CustomFieldValue
from app.models.custom_records import CustomRecord, CustomRecordType, RecordLink, RecordRelationship
from app.models.system_tests import SystemTestCase, SystemTestResult, SystemTestRun, SystemTestSuite
from app.models.security_tests import SecurityTestResult, SecurityTestRun
from app.models.field_service import (
    FsAbsence,
    FsActivity,
    FsActivityTemplate,
    FsAssetDetail,
    FsAssetWarranty,
    FsCharge,
    FsEngineer,
    FsEntitlement,
    FsExpense,
    FsInventoryLevel,
    FsInventoryLocation,
    FsInventoryTransaction,
    FsMeasurement,
    FsPartMovement,
    FsPmAction,
    FsPmPlan,
    FsReading,
    FsRepair,
    FsRequestDetail,
    FsServiceRegion,
    FsTimeEntry,
    FsWarranty,
)
from app.models.flows import FlowDefinition
from app.models.lifecycle import (
    AssignmentRule,
    EntityAssignmentHistory,
    EntityRecordMeta,
    EntityStateHistory,
    Position,
    PositionMember,
    StateModel,
    StateModelState,
    StateModelTransition,
)
from app.models.feasibility import (
    FeasibilityAssessment,
    FeasibilityCheckResult,
    FeasibilityCheckType,
    FeasibilityOutcome,
)
from app.models.fulfillment import Asset, AssetStatus, Proposal, ProposalStatus
from app.models.identity import IdentityVerification, IdentityVerificationProvider, VerificationStatus
from app.models.intent_catalog import IntentSetting
from app.models.intent_log import DomainEvent, IntentExecutionLog
from app.models.org import AppRole, Department, UserAppRole
from app.models.order_mgmt import (
    OmAgreement,
    OmCreditCheck,
    OmCreditProfile,
    OmFavorite,
    OmLine,
    OmLineChange,
    OmOpportunityRevenue,
    OmOrderDetail,
    OmOrderRevision,
    OmPayment,
    OmPromotion,
    OmQuoteDetail,
    OmRecommendation,
    OmShipment,
    OmShipmentLine,
    OmShippingMethod,
    OmTaxRule,
)
from app.models import comms  # noqa: F401,E402  (Communications tables - see models/comms.py)
from app.models.orchestration_policy import OrchestrationMode, OrchestrationPolicy
from app.models.orders import (
    BillingAccount,
    BillingAdjustment,
    Order,
    OrderItem,
    OrderMilestone,
    OrderProfile,
    Resource,
    ServiceOrder,
)
from app.models.pages import LeadProduct, PageLayout, PageVersion, ValidationRule
from app.models.ponr import PonrPolicy
from app.models.product_model import (
    ProductClass,
    ProductComponent,
    ProductInstance,
    ProductModelTest,
    ProductModelVersion,
    ProductRule,
    ProductSlotDomain,
)
from app.models.process import PriceList, PriceListItem, ProcessRole
from app.models.product_config import (
    AttributePriceImpact,
    OfferingAttribute,
    OfferingAttributeRule,
    OrderItemConfig,
    QuoteItemConfig,
    QuoteTerms,
)
from app.models.sla import SlaClock, SlaClockStatus, SlaPolicy
from app.models.subscriptions import (
    LicenseEdition,
    LicenseEvent,
    LicenseInvoice,
    LicenseProduct,
    LicenseRequest,
    LicensingSettings,
    SubscriptionLine,
    TenantSubscription,
    UserLicense,
)
from app.models.tenant import Tenant, TenantVertical
from app.models.testing import TestRun, TestRunStatus

__all__ = [
    "LicenseEdition",
    "LicenseEvent",
    "LicenseInvoice",
    "LicenseProduct",
    "LicenseRequest",
    "LicensingSettings",
    "SubscriptionLine",
    "TenantSubscription",
    "UserLicense",
    "AiSettings",
    "AnalyticsReport",
    "Tenant",
    "TenantVertical",
    "ProductSpecification",
    "ProductOffering",
    "PricePlan",
    "BundleEligibilityRule",
    "BundleCompatibilityRule",
    "IntentExecutionLog",
    "IntentSetting",
    "DomainEvent",
    "Party",
    "TerritoryRule",
    "Lead",
    "LeadStatus",
    "Opportunity",
    "Quote",
    "QuoteItem",
    "ApprovalChainTemplate",
    "ApprovalChainTier",
    "ApprovalChainInstance",
    "ApprovalStepInstance",
    "FeasibilityResult",
    "FeasibilityAssessment",
    "FeasibilityCheckResult",
    "FeasibilityCheckType",
    "FeasibilityOutcome",
    "PonrPolicy",
    "Proposal",
    "ProposalStatus",
    "Asset",
    "AssetStatus",
    "OrchestrationPolicy",
    "OrchestrationMode",
    "Order",
    "OrderItem",
    "OrderMilestone",
    "OrderProfile",
    "PartyProfile",
    "OpportunityConfig",
    "QuotePurchaseOrder",
    "QuotePriceOverride",
    "OfferingAttribute",
    "AttributePriceImpact",
    "OfferingAttributeRule",
    "QuoteTerms",
    "QuoteItemConfig",
    "OrderItemConfig",
    "PriceList",
    "PriceListItem",
    "ProcessRole",
    "ServiceOrder",
    "Resource",
    "BillingAccount",
    "BillingAdjustment",
    "Technician",
    "TroubleTicket",
    "IncidentCorrelation",
    "RootCauseAnalysis",
    "WorkOrder",
    "TechnicianAssignment",
    "CompletionEvidence",
    "SlaPolicy",
    "SlaClock",
    "SlaClockStatus",
    "ProductAttributeDefinition",
    "ProductAttributeValue",
    "AttributeConstraintRule",
    "ServiceAccount",
    "C360Layout",
    "DataConnector",
    "IdentityVerificationProvider",
    "IdentityVerification",
    "VerificationStatus",
    "TestRun",
    "TestRunStatus",
    "User",
    "UserRole",
    "CustomFieldDefinition",
    "CustomFieldValue",
    "CustomRecordType",
    "CustomRecord",
    "RecordRelationship",
    "RecordLink",
    "SystemTestSuite",
    "SystemTestCase",
    "SystemTestRun",
    "SystemTestResult",
    "FlowDefinition",
    "StateModel",
    "StateModelState",
    "StateModelTransition",
    "Position",
    "PositionMember",
    "AssignmentRule",
    "EntityRecordMeta",
    "EntityAssignmentHistory",
    "EntityStateHistory",
    "Department",
    "AppRole",
    "UserAppRole",
    "BimInterface",
    "BimJob",
    "PageLayout",
    "ValidationRule",
    "LeadProduct",
    "ProductComponent",
    "ProductRule",
    "ProductSlotDomain",
    "ProductClass",
    "ProductModelVersion",
    "ProductModelTest",
    "ProductInstance",
    "FsServiceRegion",
    "FsEngineer",
    "FsAbsence",
    "FsActivityTemplate",
    "FsEntitlement",
    "FsWarranty",
    "FsAssetWarranty",
    "FsAssetDetail",
    "FsMeasurement",
    "FsReading",
    "FsRequestDetail",
    "FsActivity",
    "FsTimeEntry",
    "FsExpense",
    "FsPartMovement",
    "FsInventoryLocation",
    "FsInventoryLevel",
    "FsInventoryTransaction",
    "FsPmPlan",
    "FsPmAction",
    "FsRepair",
    "FsCharge",
]
from app.models import training  # noqa: F401
from app.models import abo  # noqa: F401
from app.models import quote_docs  # noqa: F401
from app.models import product_content  # noqa: F401
from app.models import master_data  # noqa: F401
from app.models import fulfillment_orders  # noqa: F401
from app.models import inventory  # noqa: F401
from app.models import mobile  # noqa: F401
from app.models import bulk_orders  # noqa: F401
from app.models import audit_chain  # noqa: F401
from app.models import notifications  # noqa: F401
from app.models import function_map  # noqa: F401
from app.models import change_control  # noqa: F401
from app.models import use_cases  # noqa: F401
from app.models import integration_hub  # noqa: F401
from app.models import campaigns  # noqa: F401
from app.models import architecture  # noqa: F401
from app.models import portal  # noqa: F401
from app.models import csr  # noqa: F401
from app.models import product_master  # noqa: F401
from app.models import svcops  # noqa: F401
from app.models import revision  # noqa: F401
from app.models import materials  # noqa: F401
from app.models import gis  # noqa: F401
from app.models import performance  # noqa: F401
from app.models import lead_tracking  # noqa: F401
from app.models import field_app  # noqa: F401
