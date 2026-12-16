import uuid

from rest_framework import status
from rest_framework.permissions import IsAuthenticated
from rest_framework.response import Response
from rest_framework.views import APIView

from . import services
from .models import WebhookEndpoint
from .serializers import (
    WebhookEndpointCreateSerializer,
    WebhookEndpointDetailSerializer,
    WebhookEndpointSerializer,
    WebhookEndpointUpdateSerializer,
)

NOT_FOUND = {'detail': 'Not found.'}


def _admin_company(user):
    """The company of a company admin, or None for anyone else."""
    if hasattr(user, 'company_admin'):
        return user.company_admin.company
    return None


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
        endpoint = self._get_endpoint(request, pk)
        if endpoint is None:
            return Response(NOT_FOUND, status=status.HTTP_404_NOT_FOUND)
        return Response(WebhookEndpointDetailSerializer(endpoint).data)

    def patch(self, request, pk):
        endpoint = self._get_endpoint(request, pk)
        if endpoint is None:
            return Response(NOT_FOUND, status=status.HTTP_404_NOT_FOUND)
        serializer = WebhookEndpointUpdateSerializer(endpoint, data=request.data, partial=True)
        serializer.is_valid(raise_exception=True)
        changes = dict(serializer.validated_data)
        changes.pop('event_type', None)  # validated as unchanged
        endpoint = services.update_endpoint(endpoint, **changes)
        return Response(WebhookEndpointDetailSerializer(endpoint).data)

    def delete(self, request, pk):
        endpoint = self._get_endpoint(request, pk)
        if endpoint is None:
            return Response(NOT_FOUND, status=status.HTTP_404_NOT_FOUND)
        services.delete_endpoint(endpoint)
        return Response(status=status.HTTP_204_NO_CONTENT)

    def _get_endpoint(self, request, pk):
        company = _admin_company(request.user)
        if company is None:
            return None
        try:
            uuid.UUID(pk)
        except ValueError:
            return None
        return WebhookEndpoint.objects.filter(pk=pk, company=company).first()
