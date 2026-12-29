"""QRpen exception hierarchy."""


class QrpenError(Exception):
    """Base exception for QRpen."""


class QrConfigurationError(QrpenError, ValueError):
    """Raised for invalid public API configuration."""


class QrEncodingError(QrpenError, ValueError):
    """Raised when input cannot be encoded."""


class QrCapacityError(QrEncodingError):
    """Raised when input exceeds the supported QR capacity."""


class QrRenderError(QrpenError):
    """Raised when rendering fails."""
