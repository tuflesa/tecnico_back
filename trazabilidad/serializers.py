from rest_framework import serializers
from .models import Acumulador, Flejes, Tubos
from estructura.serializers import ZonaSerializer

class AcumuladorSerializer(serializers.ModelSerializer):
    zona = ZonaSerializer(many=False)
    class Meta:
        model = Acumulador
        fields = '__all__'

class TubosSerializer(serializers.ModelSerializer):
    descripcion = serializers.SerializerMethodField()
    xIdMontaje = serializers.CharField(
        source='montaje.xIdMontaje',
        read_only=True,
        allow_null=True
    )
    class Meta:
        model = Tubos
        fields = [
            'id', 'n_tubos', 'largo', 'fleje', 'dim1', 'dim2',
            'fecha_entrada', 'fecha_salida', 'montaje',
            'IdArticulo', 'descripcion', 'cantidad_asignada', 'cantidad_pendiente', 'xIdMontaje'
        ]
    def get_descripcion(self, obj):
        return obj.descripcion()

class FlejesSerializer(serializers.ModelSerializer):
    tubos = TubosSerializer(many=True)
    class Meta:
        model = Flejes
        fields = ['pos', 'idProduccion', 'IdArticulo', 'peso', 'of', 'maquina_siglas', 'descripcion', 'acumulador', 'ancho', 'espesor', 'metros_teorico', 'metros_medido', 'metros_tubo', 'tubos', 'metros_salida']

class FlejesSimpleSerializer(serializers.ModelSerializer):
    class Meta:
        model = Flejes
        fields = '__all__'

