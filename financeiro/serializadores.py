import re

from rest_framework import serializers


class DataFinanceira(serializers.DateField):
    def to_internal_value(self, data):
        if not isinstance(data, str) or not re.fullmatch(r"\d{4}-\d{2}-\d{2}", data):
            self.fail("invalid", format="AAAA-MM-DD")
        return super().to_internal_value(data)


class PeriodoFinanceiroSerializador(serializers.Serializer):
    inicio = DataFinanceira(input_formats=["%Y-%m-%d"])
    fim = DataFinanceira(input_formats=["%Y-%m-%d"])
