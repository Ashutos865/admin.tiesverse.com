"""Serializers for Assets & Finance.

The permission layer already blocks anyone without finance access, so these
serializers are only ever reached by advisory/finance/superadmin. The money
fields are nonetheless dropped when `show_money` is false in the context — a
second line of defence, so a future endpoint that forgets to gate cannot leak
amounts by accident.
"""
from rest_framework import serializers

from .models import (
    AssetItem, ExchangeRate, FinanceAuditLog, FinanceCategory, PurchaseRequest,
    Subscription,
)

MONEY_FIELDS = ('amount', 'currency', 'amount_inr', 'fx_rate', 'fx_date', 'fx_missing')


class MoneyAwareSerializer(serializers.ModelSerializer):
    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        if self.context.get('show_money') is False:
            for f in MONEY_FIELDS + ('approved_amount',):
                self.fields.pop(f, None)

    def validate(self, attrs):
        """Every row must say what it is: either one of the categories Finance
        has defined, or a line of free text.

        There is no built-in category list any more — it was equipment language
        that stopped applying once assets left the page — so a row with neither
        would land in the ledger as a bare amount with no description at all.
        """
        attrs = super().validate(attrs)
        custom = attrs.get('custom_category', getattr(self.instance, 'custom_category', None))
        if custom:
            # A chosen category is the description; drop any stale free text so
            # the row does not carry two competing answers.
            attrs['category_other'] = ''
            return attrs

        said = (attrs.get('category_other')
                or getattr(self.instance, 'category_other', '') or '').strip()
        if not said:
            raise serializers.ValidationError(
                {'category_other': 'Say what this is for — pick a category, or '
                                   'describe it, so the ledger still makes sense later.'})
        attrs['category_other'] = said
        return attrs


class ExchangeRateSerializer(serializers.ModelSerializer):
    class Meta:
        model = ExchangeRate
        fields = ['id', 'currency', 'rate_to_inr', 'on_date', 'source', 'is_manual']
        read_only_fields = ['id', 'source']


class AssetItemSerializer(MoneyAwareSerializer):
    assigned_to_name = serializers.CharField(
        source='assigned_to.candidate_name', read_only=True, default='')
    custom_category_name = serializers.CharField(
        source='custom_category.name', read_only=True, default='')

    class Meta:
        model = AssetItem
        fields = [
            'id', 'name', 'category', 'category_other', 'custom_category', 'custom_category_name', 'serial', 'vendor',
            'purchase_date', 'warranty_until', 'condition', 'status',
            'assigned_to', 'assigned_to_name', 'assigned_at', 'notes',
            'amount', 'currency', 'amount_inr', 'fx_rate', 'fx_date', 'fx_missing',
            'created_at', 'updated_at',
        ]
        # INR values are derived and frozen by the service layer, never posted.
        read_only_fields = ['id', 'amount_inr', 'fx_rate', 'fx_date', 'fx_missing',
                            'created_at', 'updated_at']

    def validate_name(self, v):
        v = (v or '').strip()
        if not v:
            raise serializers.ValidationError('Give the asset a name.')
        return v


class SubscriptionSerializer(MoneyAwareSerializer):
    owner_name = serializers.CharField(
        source='owner.candidate_name', read_only=True, default='')
    yearly_inr = serializers.SerializerMethodField()

    class Meta:
        model = Subscription
        fields = [
            'id', 'name', 'vendor', 'plan', 'cycle', 'seats',
            'started_on', 'renews_on', 'auto_renew', 'is_active',
            'owner', 'owner_name', 'notes',
            'amount', 'currency', 'amount_inr', 'fx_rate', 'fx_date', 'fx_missing',
            'yearly_inr', 'created_at', 'updated_at',
        ]
        read_only_fields = ['id', 'amount_inr', 'fx_rate', 'fx_date', 'fx_missing',
                            'created_at', 'updated_at']

    def get_yearly_inr(self, obj):
        if self.context.get('show_money') is False:
            return None
        v = obj.yearly_inr
        return float(v) if v is not None else None

    def validate_name(self, v):
        v = (v or '').strip()
        if not v:
            raise serializers.ValidationError('Give the subscription a name.')
        return v


class PurchaseRequestSerializer(MoneyAwareSerializer):
    requested_by_name = serializers.CharField(
        source='requested_by.candidate_name', read_only=True, default='')
    custom_category_name = serializers.CharField(
        source='custom_category.name', read_only=True, default='')
    linked_asset_name = serializers.CharField(
        source='linked_asset.name', read_only=True, default='')

    class Meta:
        model = PurchaseRequest
        fields = [
            'id', 'title', 'description', 'category', 'category_other', 'custom_category', 'custom_category_name', 'justification',
            'needed_by', 'raised_on',
            'requested_by', 'requested_by_name',
            'status', 'approved_amount', 'approved_on',
            'decided_by_name', 'decided_at', 'decision_note',
            'invoice_url', 'invoice_no', 'invoice_label', 'invoice_drive_id', 'paid_on',
            'payment_method', 'paid_by_name',
            'card_last4', 'card_label', 'upi_id', 'upi_reference',
            'linked_asset', 'linked_asset_name', 'linked_subscription',
            'amount', 'currency', 'amount_inr', 'fx_rate', 'fx_date', 'fx_missing',
            'created_at', 'updated_at',
        ]
        # Status and the decision trail move only through the service layer, so
        # a client cannot post itself an approval.
        read_only_fields = [
            'id', 'status', 'approved_amount', 'approved_on',
            'decided_by_name', 'decided_at',
            'amount_inr', 'fx_rate', 'fx_date', 'fx_missing',
            'created_at', 'updated_at',
            # Payment details are readable here but only writable through
            # /paid/ and /payment/, which are Finance-only and record every
            # change in the audit log with its old and new value. Leaving them
            # writable on the plain PATCH would let a detail change with no
            # trace of what it used to be — and let advisory edit the payment
            # record of their own request.
            'invoice_label', 'invoice_drive_id', 'paid_on', 'payment_method', 'paid_by_name',
            'card_last4', 'card_label', 'upi_id', 'upi_reference',
        ]

    def validate_title(self, v):
        v = (v or '').strip()
        if not v:
            raise serializers.ValidationError('Say what is being requested.')
        return v

    def validate_amount(self, v):
        if v is None or v < 0:
            raise serializers.ValidationError('Enter the cost.')
        return v


class FinanceAuditLogSerializer(serializers.ModelSerializer):
    class Meta:
        model = FinanceAuditLog
        fields = ['id', 'actor_name', 'action', 'object_type', 'object_id',
                  'detail', 'created_at']
        read_only_fields = fields


class FinanceCategorySerializer(serializers.ModelSerializer):
    in_use = serializers.SerializerMethodField()

    class Meta:
        model = FinanceCategory
        fields = ['id', 'name', 'description', 'is_active', 'in_use', 'created_at']
        read_only_fields = ['id', 'in_use', 'created_at']

    def get_in_use(self, obj):
        """Whether anything references it — the UI warns before deleting."""
        return obj.assets.count() + obj.requests.count()

    def validate_name(self, v):
        v = (v or '').strip()
        if not v:
            raise serializers.ValidationError('Give the category a name.')
        return v
