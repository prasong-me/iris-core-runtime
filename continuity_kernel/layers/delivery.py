"""Layer 7: deliver results without upgrading their evidence status."""
class DeliveryLayer:
    def deliver(self, port, result):
        if port is None:
            return {"status": "NOT_CONFIGURED"}
        return port.deliver(result)
