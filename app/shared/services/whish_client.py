import logging
from typing import Optional, Dict, Any
import httpx
from fastapi import HTTPException, status
from app.core.config import get_settings
from app.common.enums import PaymentCurrency

logger = logging.getLogger("learny.whish_client")


class WhishPayClientError(Exception):
    """Exception raised when Whish Pay returns an operational or business failure."""
    def __init__(self, message: str, code: Optional[str] = None, dialog: Optional[Dict[str, Any]] = None):
        super().__init__(message)
        self.code = code
        self.dialog = dialog


class WhishPayClient:
    """
    Dedicated client for communicating with Whish Pay Web Service API.
    Supports both Sandbox (testing) and Production environments according to Whish spec v1.4.4.
    """

    def __init__(self):
        self.settings = get_settings()

    @property
    def base_url(self) -> str:
        return self.settings.whish_base_url.rstrip("/")

    def _get_headers(self) -> Dict[str, str]:
        if not self.settings.WHISH_CHANNEL_ID or not self.settings.WHISH_SECRET:
            logger.error("[Whish Pay] WHISH_CHANNEL_ID or WHISH_SECRET is missing from environment variables.")
            raise HTTPException(
                status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
                detail="Payment gateway credentials are not configured on the server."
            )

        return {
            "channel": str(self.settings.WHISH_CHANNEL_ID),
            "secret": str(self.settings.WHISH_SECRET),
            "websiteUrl": str(self.settings.WHISH_WEBSITE_URL),
            "User-Agent": str(self.settings.WHISH_USER_AGENT),
            "Content-Type": "application/json",
        }

    @staticmethod
    def format_amount(amount: float, currency: PaymentCurrency | str = PaymentCurrency.USD) -> str:
        """
        Formats amount strictly per Whish requirements:
        Only USD ($) is supported.
        - USD: String with up to 2 decimal places (minimum 1.00).
        """
        curr_str = currency.value if isinstance(currency, PaymentCurrency) else str(currency).upper()
        if curr_str != PaymentCurrency.USD.value:
            raise ValueError(f"Only USD ($) payments are supported. Currency '{curr_str}' is rejected.")
        if amount < 1.00:
            raise ValueError("Minimum Whish Pay payment amount is $1.00 USD.")
        return f"{amount:.2f}"


    async def _request_raw(self, method: str, endpoint: str, **kwargs) -> Dict[str, Any]:
        """
        Performs an HTTP request to Whish and returns the raw JSON response
        without inspecting the Whish status envelope. Use this for endpoints
        where status:false is a valid business response (e.g. collect/status
        returns status:false with collectStatus:'failed' for expired payments).
        """
        url = f"{self.base_url}{endpoint}"
        headers = self._get_headers()

        timeout = httpx.Timeout(20.0, connect=10.0)
        async with httpx.AsyncClient(timeout=timeout) as client:
            try:
                response = await client.request(method, url, headers=headers, **kwargs)
                response.raise_for_status()
                data = response.json()
            except httpx.HTTPStatusError as e:
                logger.error(f"[Whish Pay] HTTP status error on {method} {url}: {e.response.status_code} - {e.response.text}")
                raise HTTPException(
                    status_code=status.HTTP_502_BAD_GATEWAY,
                    detail=f"Whish gateway returned error {e.response.status_code}."
                )
            except httpx.RequestError as e:
                logger.error(f"[Whish Pay] Network connection error on {method} {url}: {e}")
                raise HTTPException(
                    status_code=status.HTTP_504_GATEWAY_TIMEOUT,
                    detail="Payment gateway is currently unreachable. Please try again shortly."
                )

        return data

    async def _request(self, method: str, endpoint: str, **kwargs) -> Dict[str, Any]:
        """
        Performs an HTTP request and validates the Whish status envelope.
        Raises WhishPayClientError if status is not True.
        Use for create/refund operations where status:false means an error.
        """
        data = await self._request_raw(method, endpoint, **kwargs)

        # Inspect Whish response envelope: status, code, dialog, data
        is_success = data.get("status") is True
        error_code = data.get("code")
        dialog = data.get("dialog")

        if not is_success:
            dialog_msg = dialog.get("message") if isinstance(dialog, dict) else None
            err_msg = dialog_msg or f"Whish transaction error: {error_code or 'operation_failed'}"
            logger.warning(f"[Whish Pay] Operation failed: code={error_code}, dialog={dialog}")
            raise WhishPayClientError(message=err_msg, code=error_code, dialog=dialog)

        return data

    async def create_payment(
        self,
        amount: float,
        currency: PaymentCurrency | str,
        external_id: str,
        invoice: str,
        success_callback_url: str,
        failure_callback_url: str,
        success_redirect_url: str,
        failure_redirect_url: str,
    ) -> Dict[str, Any]:
        """
        Creates a payment session on Whish Pay and returns the collectUrl.
        Endpoint: POST /payment/whish
        """
        formatted_amount = self.format_amount(amount, currency)
        curr_str = currency.value if isinstance(currency, PaymentCurrency) else str(currency).upper()

        payload = {
            "amount": formatted_amount,
            "currency": curr_str,
            "invoice": invoice,
            "externalId": str(external_id),
            "successCallbackUrl": success_callback_url,
            "failureCallbackUrl": failure_callback_url,
            "successRedirectUrl": success_redirect_url,
            "failureRedirectUrl": failure_redirect_url,
        }

        logger.info(f"[Whish Pay] Creating payment: externalId={external_id}, amount={formatted_amount} {curr_str}")
        response = await self._request("POST", "/payment/whish", json=payload)
        return response

    async def get_payment_status(
        self,
        currency: PaymentCurrency | str,
        external_id: str,
    ) -> Dict[str, Any]:
        """
        Queries the current collection status of a payment.
        Endpoint: POST /payment/collect/status
        Response data contains: collectStatus ('pending', 'success', 'failed', 'refunded', 'unknown'),
        and payerPhoneNumber.

        Uses _request_raw because Whish returns status:false for failed/expired
        payments which is a valid business outcome (collectStatus:'failed'),
        not an operational error.
        """
        curr_str = currency.value if isinstance(currency, PaymentCurrency) else str(currency).upper()
        payload = {
            "currency": curr_str,
            "externalId": str(external_id),
        }

        logger.info(f"[Whish Pay] Checking status: externalId={external_id}, currency={curr_str}")
        response = await self._request_raw("POST", "/payment/collect/status", json=payload)
        return response

    async def refund_payment(
        self,
        currency: PaymentCurrency | str,
        external_id: str,
        refund_reason: Optional[str] = None,
    ) -> Dict[str, Any]:
        """
        Initiates a refund for a previously successful Whish Pay transaction.
        Endpoint: POST /payment/whish/refund
        Note: Requires egress IP whitelisting on Whish side.
        """
        curr_str = currency.value if isinstance(currency, PaymentCurrency) else str(currency).upper()
        payload = {
            "currency": curr_str,
            "externalId": str(external_id),
            "refundReason": refund_reason or "Customer requested refund",
        }

        logger.info(f"[Whish Pay] Issuing refund: externalId={external_id}")
        response = await self._request("POST", "/payment/whish/refund", json=payload)
        return response

    async def get_account_balance(
        self,
        currency: PaymentCurrency | str = PaymentCurrency.USD,
    ) -> Dict[str, Any]:
        """
        Returns the merchant account balance from Whish.
        Endpoint: GET /payment/account/balance?currency={currency}
        """
        curr_str = currency.value if isinstance(currency, PaymentCurrency) else str(currency).upper()
        response = await self._request("GET", f"/payment/account/balance?currency={curr_str}")
        return response


whish_client = WhishPayClient()
