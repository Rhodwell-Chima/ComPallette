"""Build deterministic event receipts; transports publish only after commit."""
from rest_framework.exceptions import APIException

from .device_trust import device_key, sign


class IdentityConflict(APIException):
    status_code = 409
    default_code = 'IDENTITY_CONFLICT'

    def __init__(self):
        super().__init__({
            'error_code': 'IDENTITY_CONFLICT',
            'error': 'This event identity is already bound to different content.',
        })


def bind_verified_digest(event, verified):
    """Caller holds the sender row lock, serializing all its event deliveries."""
    if event.body_digest is None:
        stored = event.payload
        if (not isinstance(stored, dict) or stored.get('ver') != 3
                or stored.get('signed_body') != verified['signed_body']):
            raise IdentityConflict()
        # Upgrade only exact C2 signed bytes, never unknown legacy records.
        event.body_digest = verified['body_digest']
        event.save(update_fields=['body_digest'])
    elif event.body_digest != verified['body_digest']:
        raise IdentityConflict()


def add_persistence_receipt(result, node, event, installation):
    result['body_digest'] = event.body_digest
    if event.event_type not in ('ALERT', 'LOCAL_ACK'):
        return
    body = {
        'kind': 'PERSISTENCE_RECEIPT',
        'status': 'PERSISTED',
        'installation_id': installation,
        'hardware_id': node.hardware_id,
        'sender': node.pk,
        'event_type': event.event_type,
        'seq': event.sequence,
        'body_digest': event.body_digest,
    }
    result['persistence_receipt'] = {
        'hardware_id': node.hardware_id,
        **sign(body, device_key(node.hardware_id, node.site_id)),
    }
