class FakeOanda:
    def __init__(self, result=None, error=None):
        self.result, self.error = result, error
        self.calls = []

    def place_order(self, symbol, units):
        self.calls.append(("place_order", symbol, units))
        if self.error:
            raise self.error
        return self.result

    def close_position(self, symbol):
        self.calls.append(("close_position", symbol))
        if self.error:
            raise self.error
        return self.result