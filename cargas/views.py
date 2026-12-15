from datetime import date
from django.db.models import Q
from django.utils.dateparse import parse_date
from rest_framework import viewsets, status
from rest_framework.response import Response
from .serializers import AgenciaSerializer, CargaSerializer, CargaSimpleSerializer, BasculaSerializer, LlamadaSimpleSerializer, UltimasLlamadasSerializer, SituacionSerializer
from django_filters import rest_framework as filters
from .models import Agencia, Carga, Bascula, Llamada, Situacion
from django.db.models import Q, Case, When, Value, IntegerField

ESTADO_TERMINADOS = 'Terminados'   # Estados.nombre_estado

class AgenciaFilter(filters.FilterSet):
    class Meta:
        model = Agencia
        fields = {
            'nombre': ['icontains'],
            'observaciones': ['icontains']
        }

class SituacionesFilter(filters.FilterSet):
    class Meta:
        model = Situacion
        fields = {
            'estado': ['exact'],
        }

class AgenciaViewSet(viewsets.ModelViewSet):
    serializer_class = AgenciaSerializer
    queryset = Agencia.objects.all()
    filterset_class = AgenciaFilter

class BasculaViewSet(viewsets.ModelViewSet):
    serializer_class = BasculaSerializer
    queryset = Bascula.objects.all()

class CargaFilter(filters.FilterSet):
    class Meta:
        model = Carga
        fields = {
            'empresa': ['exact'],
            'fecha_entrada': ['exact'],
            'bruto': ['isnull'],
            'fecha_prevista': ['exact', 'lte'],
        }

class CargaListViewSet(viewsets.ReadOnlyModelViewSet):
    serializer_class = CargaSerializer
    queryset = Carga.objects.all() 

    def get_queryset(self):
        # Para el detalle (/lista/<id>/) no se aplican los filtros de la lista
        if self.action != 'list':
            return Carga.objects.all()

        p = self.request.query_params
        fecha = parse_date(p.get('fecha', '')) or date.today()
        estado = p.get('estado', 'pendientes').lower()      # pendientes | terminados | todos

        es_terminado = Q(situacion__estado__nombre_estado=ESTADO_TERMINADOS)
        pendientes = Q(fecha_prevista__lte=fecha) & ~es_terminado
        terminados = es_terminado & Q(fecha_salida__date=fecha)

        qs = Carga.objects.select_related('situacion', 'agencia')

        if p.get('empresa'):
            qs = qs.filter(empresa_id=p['empresa'])

        if estado == 'terminados':
            qs = qs.filter(terminados).order_by('fecha_salida')
        elif estado == 'todos':
            qs = qs.filter(pendientes | terminados).order_by('fecha_prevista', 'id')
        else:
            qs = qs.filter(pendientes).order_by('fecha_prevista', 'id')

        # Orden por situación según la destreza (ids separados por comas y luego lo configuramos en el frontend)
        orden = [int(i) for i in p.get('orden_situacion', '').split(',') if i.strip().isdigit()]
        if orden and estado != 'terminados':
            qs = qs.annotate(
                orden_sit=Case(
                    *[When(situacion_id=sid, then=Value(pos)) for pos, sid in enumerate(orden)],
                    default=Value(len(orden)), 
                    output_field=IntegerField(),
                )
            ).order_by('orden_sit', 'fecha_prevista', 'id')

        if p.get('situacion'):
            qs = qs.filter(situacion_id=p['situacion'])
        if p.get('excluir_situacion'):
            qs = qs.exclude(situacion_id=p['excluir_situacion'])

        return qs

class CargaViewSet(viewsets.ModelViewSet):
    serializer_class = CargaSimpleSerializer
    queryset = Carga.objects.all()
    filterset_class = CargaFilter

class LlamadaViewSet(viewsets.ModelViewSet):
    serializer_class = LlamadaSimpleSerializer
    queryset = Llamada.objects.all()

class UltimasLlamadasFilter(filters.FilterSet):
    class Meta:
        model = Llamada
        fields = {
            'carga__empresa': ['exact'],
            'carga__bruto': ['isnull']
        }

class UltimasLlamadasViewSet(viewsets.ModelViewSet):
    serializer_class = UltimasLlamadasSerializer
    queryset = Llamada.objects.all().order_by('-fecha', '-hora')
    filterset_class = UltimasLlamadasFilter

class SituacionViewSet(viewsets.ReadOnlyModelViewSet):
    queryset = Situacion.objects.all()
    serializer_class = SituacionSerializer
    filterset_class = SituacionesFilter
