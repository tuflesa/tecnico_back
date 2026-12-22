from django.urls import path
from .trazabilidad import leerFlejesEnAcumuladores, resetPLC, leerEstadoPLC, testhoratubos, trazabilidadTubosPaquetes
from rest_framework import routers
from .views import AcumuladorViewSet, FlejesProduccionDB, FlejesViewSet, FlejesListViewSet, TubosListViewSet

router = routers.DefaultRouter()

router.register('acumuladores', AcumuladorViewSet)
router.register('flejes', FlejesViewSet)
router.register('flejesLista', FlejesListViewSet)
router.register('tubosLista', TubosListViewSet, basename='tubosLista')

urlpatterns = [
    path('leerFlejes/', leerFlejesEnAcumuladores),
    path('resetPLC/', resetPLC),
    path('leerFlejesProduccionDB/', FlejesProduccionDB.as_view()),
    path('leerEstadoPLC/', leerEstadoPLC),
    path('tubosPaquetes/', trazabilidadTubosPaquetes),
    path('testhoratubos/', testhoratubos)
] + router.urls