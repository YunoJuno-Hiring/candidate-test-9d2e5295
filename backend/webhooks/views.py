import uuid

from django.db.models import Prefetch
from rest_framework import status
from rest_framework.permissions import IsAuthenticated
from rest_framework.response import Response
from rest_framework.views import APIView

from . import services
from .models import WebhookDelivery, WebhookDeliveryAttempt, WebhookEndpoint
from .serializers import (
    WebhookDeliverySerializer,
    WebhookEndpointCreateSerializer,
    WebhookEndpointDetailSerializer,
    WebhookEndpointSerializer,
    WebhookEndpointUpdateSerializer,
)

NOT_FOUND = {'detail': 'Not found.'}

DELIVERY_LOG_LIMIT = 50


def _admin_company(user):
    """The company of a company admin, or None for anyone else."""
    if hasattr(user, 'company_admin'):
        return user.company_admin.company
    return None


def _is_uuid(value):
    try:
        uuid.UUID(value)
    except ValueError:
        return False
    return True


def _get_endpoint(request, pk):
    """The admin's own non-deleted endpoint, or None (the caller answers 404)."""
    company = _admin_company(request.user)
    if company is None or not _is_uuid(pk):
        return None
    return WebhookEndpoint.objects.filter(pk=pk, company=company).first()


class WebhookEndpointListCreateView(APIView):
    permission_classes = [IsAuthenticated]

    def get(self, request):
        company = _admin_company(request.user)
        if company is None:
            return Response(NOT_FOUND, status=status.HTTP_404_NOT_FOUND)
        qs = WebhookEndpoint.objects.filter(company=company).order_by('-created_at')
        return Response(WebhookEndpointSerializer(qs, many=True).data)

    def post(self, request):
        company = _admin_company(request.user)
        if company is None:
            return Response(NOT_FOUND, status=status.HTTP_404_NOT_FOUND)
        serializer = WebhookEndpointCreateSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        endpoint = services.create_endpoint(company, request.user, **serializer.validated_data)
        return Response(WebhookEndpointDetailSerializer(endpoint).data, status=status.HTTP_201_CREATED)


class WebhookEndpointDetailView(APIView):
    permission_classes = [IsAuthenticated]

    def get(self, request, pk):
        endpoint = _get_endpoint(request, pk)
        if endpoint is None:
            return Response(NOT_FOUND, status=status.HTTP_404_NOT_FOUND)
        return Response(WebhookEndpointDetailSerializer(endpoint).data)

    def patch(self, request, pk):
        endpoint = _get_endpoint(request, pk)
        if endpoint is None:
            return Response(NOT_FOUND, status=status.HTTP_404_NOT_FOUND)
        serializer = WebhookEndpointUpdateSerializer(endpoint, data=request.data, partial=True)
        serializer.is_valid(raise_exception=True)
        changes = dict(serializer.validated_data)
        changes.pop('event_type', None)  # validated as unchanged
        endpoint = services.update_endpoint(endpoint, **changes)
        return Response(WebhookEndpointDetailSerializer(endpoint).data)

    def delete(self, request, pk):
        endpoint = _get_endpoint(request, pk)
        if endpoint is None:
            return Response(NOT_FOUND, status=status.HTTP_404_NOT_FOUND)
        services.delete_endpoint(endpoint)
        return Response(status=status.HTTP_204_NO_CONTENT)


class WebhookEndpointTestView(APIView):
    """Queue a test event; the worker sends it and the log shows the result (D7)."""

    permission_classes = [IsAuthenticated]

    def post(self, request, pk):
        endpoint = _get_endpoint(request, pk)
        if endpoint is None:
            return Response(NOT_FOUND, status=status.HTTP_404_NOT_FOUND)
        try:
            delivery = services.send_test_event(endpoint)
        except ValueError:  # deleted since the lookup
            return Response(NOT_FOUND, status=status.HTTP_404_NOT_FOUND)
        return Response(WebhookDeliverySerializer(delivery).data, status=status.HTTP_202_ACCEPTED)


class WebhookDeliveryListView(APIView):
    """The delivery log: the company's most recent deliveries, attempts nested (D7).

    Includes deliveries to deleted endpoints, whose history is why they are
    soft-deleted (D1). `?endpoint=<id>` filters to one endpoint.
    """

    permission_classes = [IsAuthenticated]

    def get(self, request):
        company = _admin_company(request.user)
        if company is None:
            return Response(NOT_FOUND, status=status.HTTP_404_NOT_FOUND)
        qs = (
            WebhookDelivery.objects.filter(endpoint__company=company)
            .select_related('endpoint')
            .prefetch_related(
                Prefetch('attempts', queryset=WebhookDeliveryAttempt.objects.order_by('attempt_number'))
            )
            .order_by('-created_at', '-id')
        )
        endpoint_id = request.query_params.get('endpoint')
        if endpoint_id:  # an empty value means no filter
            if not _is_uuid(endpoint_id):
                return Response({'endpoint': ['Must be a valid UUID.']}, status=status.HTTP_400_BAD_REQUEST)
            qs = qs.filter(endpoint_id=endpoint_id)
        return Response(WebhookDeliverySerializer(qs[:DELIVERY_LOG_LIMIT], many=True).data)
