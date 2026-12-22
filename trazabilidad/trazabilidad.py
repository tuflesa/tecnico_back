import pyodbc
import snap7
from snap7.util import get_fstring, get_int, get_real, get_date, get_time, set_string, set_int, set_real, set_date, set_dint
from snap7.util import get_bool
from datetime import datetime
# from django.utils.timezone import now
from django.utils import timezone
from rest_framework.decorators import api_view
from django.http import HttpResponse
from rest_framework.response import Response
from .models import Acumulador, Flejes, Tubos, OF, Montaje, Paquete, TubosPorPaquete, PaquetePendiente
from velocidad.models import Parada
from django.db.models import Q, F, Sum, Min, Max
from django.db.models.functions import Substr
from datetime import date
import pytz

# Constantes
DEBUG = False
ULTIMO_FLEJE = 0
FLEJE_SIZE = 102 #98
FIN_FLEJES = 614#589
TUBO_SIZE = 38
FIFO_POS = 204 #196
FLEJE_ACTUAL = 102 #98
TRAZABILIDAD_SIZE = 844 #820
CAMBIO_OF_POS = 844
ULTIMO_TUBO = 614
TUBO_ACTUAL = 652
FLEJE_NULO = {
    'pos': 0,
    'idProduccion': '',
    'descripcion': '',
    'peso': 0,
    'of': '',
    'metros_teoricos': 0,
    'metros_salida': 0,
    'IdArticulo': 'F00000001001'
}
TUBO_NULO = {
    'of': '',
    'pos': 0,
    'idProduccion': '',
    'largo': 0,
    'nTubos':0,
    'base': 0,
    'altura': 0
}

# Funcion auxiliar para adecuar el formato del PLC a la BD
def parse_hora_plc(hora_str):
    partes = hora_str.split(':')
    if len(partes) == 4:
        _, h, m, s = partes
        if '.' in s:
            seg, ms = s.split('.')
        else:
            seg, ms = s, '000'
        return f"{int(h):02}:{int(m):02}:{int(seg):02}:{int(ms):03}"
    return hora_str

def leerTubosPLC(data, pos):
    tubo = {
        'of': get_fstring(data, pos+2, 8, False),
        'pos': get_int(data, pos+10),
        'idProduccion': get_fstring(data, pos+14, 10, False),
        'largo': get_real(data, pos+24),
        'n_tubos': get_int(data, pos+28),
        'base': get_real(data, pos+30),
        'altura': get_real(data, pos + 34)
    }
    return tubo

def leerFlejePLC(data, pos):
    fleje = {
        'of': get_fstring(data, pos+2, 8, False),
        'pos': get_int(data, pos+10),
        'idProduccion': get_fstring(data, pos+14, 10, False),
        'descripcion': get_fstring(data, pos+26, 50, True),
        'peso': get_int(data, pos+76),
        'metros_teoricos': get_real(data, pos+78),
        'metros_medidos': get_real(data, pos+82),
        'metros_salida': get_real(data, pos+98),
        'fecha_entrada': get_date(data, pos+86),
        'hora_entrada': parse_hora_plc(get_time(data, pos+88)),
        'fecha_salida': get_date(data, pos+92),
        'hora_salida': parse_hora_plc(get_time(data, pos+94)),
    }
    return fleje

def leerFIFO_FlejePLC(data, pos):
    FIFO = []
    nFlejes = get_int(data, pos)
    for i in range(4):
        FIFO.append(leerFlejePLC(data, pos+2+i*FLEJE_SIZE))

    return nFlejes, FIFO

def metros(fleje):
    # print('calculo metros teoricos')
    # print(fleje)
    espesor = float(fleje['IdArticulo'][9:])/10.0
    ancho = float(fleje['IdArticulo'][6:-3])
    metros = (fleje['peso'] *1000) / (espesor * ancho * 7.85)

    return float(metros)

def reset_tuboPLC(tubo):
    to_PLC = bytearray(TUBO_SIZE)

    set_string(to_PLC, 0, tubo['of'], 8)
    set_int(to_PLC, 10, tubo['pos'])
    set_string(to_PLC, 12, tubo['idProduccion'], 10)
    set_real(to_PLC, 24, tubo['largo'])
    set_int(to_PLC, 28, tubo['nTubos'])
    set_real(to_PLC, 30, tubo['base'])
    set_real(to_PLC, 34, tubo['altura'])

    return to_PLC

def reset_flejePLC(fleje):
    # print(fleje)
    to_PLC = bytearray(FLEJE_SIZE)
    set_string(to_PLC, 0, fleje['of'], 8)
    set_int(to_PLC, 10, fleje['pos'])
    set_string(to_PLC, 12, fleje['idProduccion'], 10)
    set_string(to_PLC, 24, fleje['descripcion'], 50)
    set_int(to_PLC, 76, fleje['peso'])
    set_real(to_PLC, 78, metros(fleje))
    now = datetime.now()
    ms = (now.hour*3600 + now.minute*60 + now.second)*1000 #tiempo desde medianoche en ms
    set_date(to_PLC, 86, now.date())
    set_dint(to_PLC, 88, ms)
    # set_string(to_PLC, 88, now.strftime("%H:%M:%S"),4)
    # set_date(to_PLC, dir+92, None)
    # set_time(to_PLC, dir+94, None)
    return to_PLC

def escribe_flejePLC(fleje):
    # print(fleje)
    to_PLC = bytearray(FLEJE_SIZE)
    set_string(to_PLC, 0, fleje['of'], 8)
    set_int(to_PLC, 10, fleje['pos'])
    set_string(to_PLC, 12, fleje['idProduccion'], 10)
    set_string(to_PLC, 24, fleje['descripcion'], 50)
    set_int(to_PLC, 76, fleje['peso'])
    set_real(to_PLC, 78, fleje['metros_teoricos'])
    return to_PLC

def reset_N_Tubos(N):
    to_PLC = bytearray(2)
    set_int(to_PLC, 0, N)
    return to_PLC

def escribe_N_FIFO(N):
    to_PLC = bytearray(2)
    set_int(to_PLC, 0, N)
    return to_PLC

def actualizarFIFO_PLC(FIFO, nFlejesNuevo, acumulador):
    # print('Actualizar Flejes PLC ...')
    # print(FIFO)
    to_PLC = escribe_N_FIFO(nFlejesNuevo)
    for i in range(nFlejesNuevo):
        to_PLC += escribe_flejePLC(FIFO[i])
    IP = acumulador.ip
    RACK = acumulador.rack
    SLOT = acumulador.slot
    DB = acumulador.db
    plc = snap7.client.Client()
    plc.connect(IP, RACK, SLOT)

    plc.db_write(DB, FIFO_POS, to_PLC)

def leerFlejesProduccionDB():
    consultaSQL = 'select a.xIdPos, a.xIdFleje, a.xIdArticulo, a.xPeso, a.xIdOF, xIdMaquina, art.xdescripcion from imp.tb_tubo_acumulador a inner join imp.tb_tubo_orden o on a.xIdOF = o.xIdOF  left join F126_DATA.imp.pl_articulos art on art.xarticulo_id = a.xIdArticulo WHERE xPesoConsumido = 0 and xTrazabilidad = 0' 
    conn_str = (
        "DRIVER={ODBC Driver 18 for SQL Server};"
        "SERVER=10.128.0.203;"
        "DATABASE=Produccion_BD;"
        "UID=reader;"
        "PWD=sololectura;"
        "TrustServerCertificate=yes;"
    )
    datos = []
    try:
        if DEBUG:
            conexion = pyodbc.connect('DRIVER={SQL Server}; SERVER=10.128.0.203;DATABASE=Produccion_BD;UID=reader;PWD=sololectura')
        else:
            conexion = pyodbc.connect(conn_str)
        cursor = conexion.cursor()
        cursor.execute(consultaSQL)
        flejes = cursor.fetchall()
        
        for fleje in flejes:
            f = {
                'pos': fleje[0],
                'idProduccion': fleje[1],
                'IdArticulo': fleje[2],
                'peso': fleje[3],
                'of': fleje[4],
                'maquina_siglas': fleje[5],
                'descripcion': fleje[6]
            }
            datos.append(f)

    except Exception as Ex:
        print(Ex)

    finally:
        conexion.close()

    return datos

@api_view(['POST'])
def leerFlejesEnAcumuladores(request):
    flejes_DB = request.data # Flejes que vienen de la base de datos
    # Para todos los acumuladores vemos si hay algún fleje que no esté ya en el accumulador
    for acc in Acumulador.objects.all():
        if (acc.of_activa):
            # Leemos ProduccionDB y actualizamos el FIFO de flejes
            of_actual = acc.of_activa
        
            flejes_maquina = [f for f in flejes_DB if f['maquina_siglas'] == acc.maquina_siglas] # Filtramos por máquina
            if (acc.maquila_siglas):
                flejes_maquila = [f for f in flejes_DB if f['maquina_siglas'] == acc.maquila_siglas]
                flejes_maquina = flejes_maquina + flejes_maquila

            flejes_of_actual = [f for f in flejes_maquina if f['of'] == of_actual]
            flejes_of_actual = sorted(flejes_of_actual, key=lambda f: f['pos']) # Ordenamos por posición

            flejes_of_siguiente = [f for f in flejes_maquina if f['of'] != of_actual]
            flejes_of_siguiente = sorted(flejes_of_siguiente, key=lambda f: f['pos']) # Ordenamos por posición

            if (acc.ip):
                # Cambio de of
                IP = acc.ip
                RACK = acc.rack
                SLOT = acc.slot
                DB = acc.db
                plc = snap7.client.Client()
                plc.connect(IP, RACK, SLOT)
                data = plc.read_area(snap7.type.Areas.DB, DB, CAMBIO_OF_POS, 1)
                cambio_OF = get_bool(data, 0, 0)
                plc.disconnect()

                # Comprobar si el último fleje ha superado el 80% de su teorico
                fl = Flejes.objects.filter(of=of_actual, finalizada=False).order_by('pos')
                ultimo_fleje_terminado = False
                if (len(fl) == 1):
                    ultimo_fleje = fl[0]
                    porcentaje = ultimo_fleje.metros_medido / ultimo_fleje.metros_teorico() 
                    if (porcentaje > 0.8):
                        ultimo_fleje_terminado =True
                    else:
                        ultimo_fleje_terminado = False

                # Condicion de cambio de OF: señal desde el PLC que indica fleje cortado + ultimo fleje terminado + hay flejes preparados de la siguiente OF
                crear_OF = False
                of_registro = None
                if (cambio_OF and len(flejes_of_siguiente)>0 and ultimo_fleje_terminado):
                    # Cierra la of actual
                    print('Cambio de OF ...')
                    next_of = flejes_of_siguiente[0]['of']
                    ultima_parada = Parada.objects.filter(
                                            zona=acc.zona,
                                            codigo__siglas='UNKNOWN'
                                        ).last()
                    hora_cambio_OF = ultima_parada.inicio()
                    OF.objects.filter(numero=of_actual, fin__isnull=True).update(fin=hora_cambio_OF)
                    if (OF.objects.filter(numero=next_of).last() == None): # Si aún no se ha creado la OF
                        crear_OF = True
                        of_registro=next_of
                        print(f'Crear cambio de OF con sensor {of_registro}')
                else:
                    print('Cambio de OF sin sensor...')
                    last_of = OF.objects.filter(numero=of_actual).last()
                    if last_of == None: # Si no se ha creado una of como la activa en acumulador la creamos
                        crear_OF = True
                        of_registro = of_actual
                        primer_fleje_of_actual = Flejes.objects.filter(of=of_actual).order_by('pos').first()
                        fecha = primer_fleje_of_actual.fecha_entrada
                        hora = primer_fleje_of_actual.hora_entrada
                        hora_cambio_OF = datetime.combine(fecha, hora).replace(tzinfo=pytz.UTC)
                        OF.objects.filter(zona=acc.zona, fin__isnull=True).update(fin=hora_cambio_OF)
                        print(f'Crear cambio de OF sin sensor {of_registro} hora inicio OF {hora_cambio_OF}')

                if crear_OF:
                    print('Crear OF ...')
                    consultaSQL =  """
                        SELECT *
                        FROM imp.tb_tubo_orden
                        WHERE xIdOF = ?
                    """

                    conn_str = (
                        "DRIVER={ODBC Driver 18 for SQL Server};"
                        "SERVER=10.128.0.203;"
                        "DATABASE=Produccion_BD;"
                        "UID=reader;"
                        "PWD=sololectura;"
                        "TrustServerCertificate=yes;"
                    )
                    conexion = pyodbc.connect(conn_str)
                    cursor = conexion.cursor()
                    cursor.execute(consultaSQL, of_registro)
                    fila = cursor.fetchone()
                    if fila:
                        grupo = fila.xIdGrupo
                    else:
                        grupo = None
                    cursor.close()
                    conexion.close()
                    OF.objects.create(numero=of_registro, inicio=hora_cambio_OF, zona=acc.zona, grupo=grupo)

            if len(flejes_of_actual) == 0 and len(flejes_of_siguiente)>0:
                next_of = flejes_of_siguiente[0]['of']
                flejes_of_siguiente = [f for f in flejes_of_siguiente if f['of'] == next_of]
                flejes_ordenados = flejes_of_siguiente
                add = True
            else: 
                flejes_ordenados = flejes_of_actual
                add = False

            # Comprobar que no hay cambios en el orden de las bobinas leidas
            # Si hay errores, borrar las bobinas a partir de la última que está bien y actualizar PLC si es necesario
            fl = Flejes.objects.filter(of=of_actual, finalizada=False)
            print('numero de flejes no consumidos ', len(fl))
            orden_flejes_OK = True
            for fleje in fl:
                pos = fleje.pos
                flejeDB = list(filter(lambda f: f['pos'] == pos, flejes_of_actual))
                if len(flejeDB)>0:
                    if fleje.idProduccion != flejeDB[0]['idProduccion']: # No coincide el orden
                        print('Cambio de orden de los flejes ...')
                        Flejes.objects.filter(of=of_actual, finalizada=False, pos__gte=pos).delete()
                        acc.n_bobina_ultima = pos - 1
                        acc.save()
                        orden_flejes_OK = False
                        break # Sale del bucle for
                else: # El fleje se ha borrado de producción DB
                    if len(fl)>1 and fleje.pos > acc.n_bobina_activa:
                        print('Fleje borrado de produccion DB...')
                        Flejes.objects.filter(of=of_actual, finalizada=False, pos__gte=pos).delete()
                        acc.n_bobina_ultima = pos - 1
                        acc.save()
                        orden_flejes_OK = False
                        break # Sale del bucle for
            
            # Añadir flejes nuevos
            flejes_a_guardar = []
            for fleje in flejes_ordenados:
                fl = Flejes.objects.filter(pos=fleje['pos'], idProduccion=fleje['idProduccion']).last()
                if (fl == None):
                    flejes_a_guardar.append(fleje) 

            # Guardar flejes nuevos en la base de datos de Técnico
            for fleje in flejes_a_guardar:
                # print(fleje)
                f = Flejes(pos=fleje['pos'], idProduccion=fleje['idProduccion'], IdArticulo=fleje['IdArticulo'],
                           peso=fleje['peso'], of=fleje['of'], maquina_siglas=fleje['maquina_siglas'],
                           descripcion=fleje['descripcion'], acumulador=acc)
                f.save()

            # Actualizar acumulador con la última bobina leida
            if len(flejes_a_guardar)>0:
                acc.n_bobina_ultima=flejes_a_guardar[-1]['pos']
                acc.save()
            else: print('No hay flejes que guardar ...')

            # Leemos el estado del PLC. 
            # Si ha terminado la bobina actual, actualizamos acumulaodor y FIFO de flejes
            # Si no ha terminado actualizamos el estado del fleje actual
            # Si hay nuevas bobinas en el FIFO de bobinas, actualizamos PLC
            if (acc.ip):
                IP = acc.ip
                RACK = acc.rack
                SLOT = acc.slot
                DB = acc.db
                plc = snap7.client.Client()
                plc.connect(IP, RACK, SLOT)

                from_PLC = plc.db_read(DB,0,TRAZABILIDAD_SIZE)
                ultimo_flejePLC = leerFlejePLC(from_PLC,ULTIMO_FLEJE)
                fleje_ActualPLC = leerFlejePLC(from_PLC,FLEJE_ACTUAL)
                # Leer ultimo tubo del PLC
                ultimo_tubo = leerTubosPLC(from_PLC, ULTIMO_TUBO) #590)
                tubo_actual = leerTubosPLC(from_PLC, TUBO_ACTUAL) #628)
                
                last_t = Tubos.objects.filter(fleje__acumulador__id=acc.id).order_by('id').last()

                ahora_local = timezone.localtime(timezone.now())
                print(f'hora local time: {ahora_local}')
                ahora = ahora_local.replace(tzinfo=timezone.utc)
                print(f'hora local registro: {ahora}')

                if last_t == None:
                    print('No hay tubos ...')
                    fl = Flejes.objects.filter(of=ultimo_tubo['of'], pos=ultimo_tubo['pos'], idProduccion=ultimo_tubo['idProduccion']).last()
                    if fl != None:
                        new_t = Tubos(n_tubos=ultimo_tubo['n_tubos'] , largo=ultimo_tubo['largo'], fleje= fl, dim1=ultimo_tubo['base'], dim2=ultimo_tubo['altura'],
                                      fecha_entrada=ahora)
                        new_t.save()
                    fl = Flejes.objects.filter(of=tubo_actual['of'], pos=tubo_actual['pos'], idProduccion=tubo_actual['idProduccion']).last()
                    if fl != None:
                        new_t = Tubos(n_tubos=tubo_actual['n_tubos'] , largo=tubo_actual['largo'], fleje= fl, dim1=tubo_actual['base'], dim2=tubo_actual['altura'],
                                      fecha_entrada=ahora)
                        new_t.save()
                else:
                    print('Hay tubos ...')             
                    if (last_t.fleje.of == ultimo_tubo['of'] and last_t.fleje.pos == ultimo_tubo['pos']
                        and last_t.fleje.idProduccion == ultimo_tubo['idProduccion'] and last_t.largo == ultimo_tubo['largo']
                        and last_t.dim1 == ultimo_tubo['base'] and last_t.dim2 == ultimo_tubo['altura']):
                        print('Actualizar ultimo tubo y crear uno nuevo')
                        montaje = Montaje.objects.filter(fin__isnull=True, of__numero=ultimo_tubo['of']).last()
                        if montaje != None:
                            print(f'Montaje último tubo: {montaje.xIdMontaje}')
                            last_t.montaje=montaje
                        last_t.n_tubos = ultimo_tubo['n_tubos']
                        last_t.fecha_salida = ahora
                        last_t.save()
                        fl = Flejes.objects.filter(of=tubo_actual['of'], pos=tubo_actual['pos'], idProduccion=tubo_actual['idProduccion']).last()
                        if fl != None:
                            montaje = Montaje.objects.filter(fin__isnull=True, of__numero=tubo_actual['of']).last()
                            new_t = Tubos(n_tubos=tubo_actual['n_tubos'] , largo=tubo_actual['largo'], fleje= fl, dim1=tubo_actual['base'], dim2=tubo_actual['altura'],
                                          fecha_entrada=ahora)
                            if montaje != None:
                                new_t.montaje=montaje
                            new_t.save()
                    else:
                        if (last_t.fleje.of == tubo_actual['of'] and last_t.fleje.pos == tubo_actual['pos']
                            and last_t.fleje.idProduccion == tubo_actual['idProduccion'] and last_t.largo == tubo_actual['largo']
                            and last_t.dim1 == tubo_actual['base'] and last_t.dim2 == tubo_actual['altura']):
                            print('Actualizar tubo actual')
                            last_t.n_tubos = tubo_actual['n_tubos']
                            last_t.largo = tubo_actual['largo'] 
                            montaje = Montaje.objects.filter(fin__isnull=True, of__numero=tubo_actual['of']).last()
                            if montaje != None:
                                print(f'Montaje actual: {montaje.xIdMontaje}')
                                last_t.montaje=montaje
                            last_t.save()
                        else:
                            print('Se crea un nuevo tubo si hay flejes ...')
                            fl = Flejes.objects.filter(of=tubo_actual['of'], pos=tubo_actual['pos'], idProduccion=tubo_actual['idProduccion']).last()
                            if fl != None:
                                new_t = Tubos(n_tubos=tubo_actual['n_tubos'] , largo=tubo_actual['largo'], fleje= fl, dim1=tubo_actual['base'], dim2=tubo_actual['altura'],
                                              fecha_entrada=ahora)
                                montaje = Montaje.objects.filter(fin__isnull=True, of__numero=tubo_actual['of']).last()
                                if montaje != None:
                                    new_t.montaje=montaje
                                new_t.save()
                
                flejeActualPLC_valido = False
                if (ultimo_flejePLC['of'] == acc.of_activa and ultimo_flejePLC['pos'] == acc.n_bobina_activa):
                    print('bobina terminada')
                    f = Flejes.objects.get(of=ultimo_flejePLC['of'], pos=ultimo_flejePLC['pos'])
                    orden = OF.objects.filter(numero=f.of).last()
                    if orden:
                        f.orden = orden
                    f.metros_medido = ultimo_flejePLC['metros_medidos']
                    f.fecha_entrada = ultimo_flejePLC['fecha_entrada']
                    f.hora_entrada = ultimo_flejePLC['hora_entrada']
                    f.fecha_salida = ultimo_flejePLC['fecha_salida']
                    f.hora_salida = ultimo_flejePLC['hora_salida']
                    f.metros_salida = ultimo_flejePLC['metros_salida']
                    f.finalizada = True
                    f.save()
                    acc.of_activa = fleje_ActualPLC['of']
                    acc.n_bobina_activa = fleje_ActualPLC['pos'] 
                    acc.save()
                    f = Flejes.objects.get(of=fleje_ActualPLC['of'], pos=fleje_ActualPLC['pos'])
                    f.fecha_entrada = ultimo_flejePLC['fecha_salida']
                    f.hora_entrada = ultimo_flejePLC['hora_salida']
                    f.save()
                else:
                    print('Misma bobina')
                    if (fleje_ActualPLC['pos']!=0):
                        print('Actualizar bobina actual')
                        print('of ', fleje_ActualPLC['of'])
                        print('pos ', fleje_ActualPLC['pos'])
                        f = Flejes.objects.get(of=fleje_ActualPLC['of'], pos=fleje_ActualPLC['pos'])
                        f.metros_medido = fleje_ActualPLC['metros_medidos']
                        f.metros_salida = fleje_ActualPLC['metros_salida']
                        f.save()
                        flejeActualPLC_valido = True
                    else:
                        print('Fleje actual PLC no valido')

                nFlejesPLC, FIFO_PLC = leerFIFO_FlejePLC(from_PLC, FIFO_POS) # 196)
                if not orden_flejes_OK: # Sobre escribe lo guardado en el PLC para corregir el orden
                    print('Corregir orden en PLC, nFlejes=0')
                    nFlejesPLC = 0
                else:
                    print('Orden de flejes ok ...')
                if (nFlejesPLC<4 and flejeActualPLC_valido):
                    add = False
                    data_to_send = 0
                    for fleje in Flejes.objects.filter(acumulador__id=acc.id ,finalizada = False).order_by('id'):
                        if (add):
                            FIFO_PLC[nFlejesPLC+data_to_send] = {
                                'of': fleje.of,
                                'pos': fleje.pos,
                                'idProduccion': fleje.idProduccion,
                                'IdArticulo': fleje.IdArticulo,
                                'descripcion': fleje.descripcion,
                                'peso': fleje.peso,
                                'metros_teoricos': fleje.metros_teorico()
                            }
                            data_to_send += 1
                            if (data_to_send+nFlejesPLC)==4:
                                add = False
                        if (fleje.pos == fleje_ActualPLC['pos'] and nFlejesPLC==0):
                            add = True
                        if (nFlejesPLC != 0 and fleje.pos == FIFO_PLC[nFlejesPLC-1]['pos']):
                            add = True
                    
                    if (data_to_send >0): 
                        # print('data_to_send', data_to_send)
                        # print('nFlejesPLC', nFlejesPLC)
                        # print('Datos para actualizar FIFO')
                        # print(FIFO_PLC)
                        actualizarFIFO_PLC(FIFO_PLC, nFlejesPLC + data_to_send, acc)
                    
            else:
                print('No hay configuración de la conexión al PLC')

        else: # No hay trazabilidad
            # Leer of activa en producción DB
            conn_str = (
                "DRIVER={ODBC Driver 18 for SQL Server};"
                "SERVER=10.128.0.203;"
                "DATABASE=Produccion_BD;"
                "UID=reader;"
                "PWD=sololectura;"
                "TrustServerCertificate=yes;"
            )
            conn = pyodbc.connect(conn_str)
            cursor = conn.cursor()

            # Obtener OF activa ---
            consulta_of = """
                SELECT xIdOF, xIdGrupo
                FROM imp.tb_tubo_orden
                WHERE xActivada <> 0
                AND xIdMaquina = ?
            """
            cursor.execute(consulta_of, (acc.maquina_siglas,))
            fila = cursor.fetchone()
            xIdOF = fila.xIdOF if fila else None
            xIdGrupo = fila.xIdGrupo if fila else None

            cursor.close()
            conn.close()

            # Ver que no quedan flejes en la of actual
            of_actual = OF.objects.filter(zona=acc.zona, fin__isnull=True).last()
            flejes_of_actual_cero = False
            if of_actual is not None:
                flejes_maquina = [f for f in flejes_DB if f['maquina_siglas'] == acc.maquina_siglas] # Filtramos por máquina
                if (acc.maquila_siglas):
                    flejes_maquila = [f for f in flejes_DB if f['maquina_siglas'] == acc.maquila_siglas]
                    flejes_maquina = flejes_maquina + flejes_maquila

                flejes_of_actual = [f for f in flejes_maquina if f['of'] == of_actual.numero]
                if len(flejes_of_actual) == 0:
                    flejes_of_actual_cero = True
            else:
                flejes_of_actual_cero = True # Si no hay of actual creamos una of
            
            # Si no existe en la base de datos se da de alta y se da de baja la que tenga fecha fin nula
            # y no hay flejes de la of actual
            print(f'cero flejes {flejes_of_actual_cero} xIdOF {xIdOF}')
            if flejes_of_actual_cero and xIdOF is not None:
                of = OF.objects.filter(numero=xIdOF, fin__isnull=True).last() # Añado fin__isnull por si dejan una orden a medias y vuelven despues
                if of is None:
                    ultima_parada = Parada.objects.filter(
                                            zona=acc.zona,
                                            codigo__siglas='UNKNOWN'
                                        ).last()
                    hora_cambio_OF = ultima_parada.inicio()
                    last_of = OF.objects.filter(zona=acc.zona, fin__isnull=True).last()
                    if last_of is not None:
                        last_of.fin=hora_cambio_OF
                        last_of.save()

                    OF.objects.create(
                        numero=xIdOF,
                        zona=acc.zona,
                        inicio=hora_cambio_OF,
                        grupo=xIdGrupo
                    )

    # Trazabilidad de tubos a paquetes                
    trazabilidadPaquetes()    

    return HttpResponse(status=201)

@api_view(['POST'])
def resetPLC(request):
    fleje = request.data
    tubo1 = {
        'of': fleje['of'],
        'pos': fleje['pos'],
        'idProduccion': fleje['idProduccion'],
        'largo': 0,
        'nTubos':0,
        'base': 0,
        'altura':0
    }
    tubo2 = {
        'of': fleje['of'],
        'pos': fleje['pos'],
        'idProduccion': fleje['idProduccion'],
        'largo': 6000.0,
        'nTubos':0,
        'base': 0,
        'altura':0
    }
    acumulador = Acumulador.objects.get(pk = fleje['acumulador'])

    # Borramos todos los flejes no finalizados
    Flejes.objects.filter(acumulador=acumulador.id, finalizada=False).delete()

    # Guarda el fleje seleccionado en la tabla de Flejes
    fl = Flejes.objects.filter(pos=fleje['pos'], idProduccion=fleje['idProduccion']).last()
    if (fl == None): # Si no existe lo crea
        fl = Flejes(pos=fleje['pos'], idProduccion=fleje['idProduccion'], IdArticulo=fleje['IdArticulo'],
                        peso=fleje['peso'], of=fleje['of'], maquina_siglas=fleje['maquina_siglas'],
                        descripcion=fleje['descripcion'], acumulador=acumulador)
        fl.save()
    else: #Si existe, lo actualiza
        fl.finalizada = False
        fl.save()

    # Borra todos los flejes de esa máquina y of con posición mayor que la seleccionada
    Flejes.objects.filter(acumulador=acumulador.id, of=fleje['of'], pos__gt=fleje['pos']).delete()

    # Creamos un tubo de fleje actual con 0 tubos
    Tubos.objects.filter(fleje__pos=fleje['pos'], fleje__idProduccion=fleje['idProduccion']).delete()
    t = Tubos(fleje=fl, largo=6000.0, n_tubos=0)
    t.save()

    # Actualiza el acumulador
    acumulador.of_activa = fleje['of']
    acumulador.n_bobina_activa = fleje['pos']
    acumulador.n_bobina_ultima = fleje['pos']
    acumulador.save()

    # Reseteamos Flejes PLC
    IP = acumulador.ip
    RACK = acumulador.rack
    SLOT = acumulador.slot
    DB = acumulador.db
    plc = snap7.client.Client()
    plc.connect(IP, RACK, SLOT)

    to_PLC = reset_flejePLC(FLEJE_NULO)
    to_PLC += reset_flejePLC(fleje)
    to_PLC += escribe_N_FIFO(0)
    for i in range(1,5):
        to_PLC += reset_flejePLC(FLEJE_NULO)

    to_PLC += reset_tuboPLC(tubo1) # Ultimo tubo
    to_PLC += reset_tuboPLC(tubo2) # Tubo actual
    to_PLC += reset_N_Tubos(0) # N tubos en fifo
    for i in range(1,5):
        to_PLC += reset_tuboPLC(TUBO_NULO)

    plc.db_write(DB, ULTIMO_FLEJE, to_PLC)

    data = {
        'id': fleje['acumulador'],
        'nombre': acumulador.nombre,
        'zona': acumulador.zona.id,
        'maquina_siglas': acumulador.maquina_siglas,
        'of_activa': acumulador.of_activa,
        'n_bobina_activa': acumulador.n_bobina_activa,
        'n_bobina_ultima': acumulador.n_bobina_ultima,
        'ip': acumulador.ip,
        'rack': acumulador.rack,
        'slot': acumulador.slot,
        'db': acumulador.db
    }

    return Response(data) # HttpResponse(status=201)

@api_view(['GET'])
def leerEstadoPLC(request):
    datos = []

    acu_id = request.GET.get('acu_id')
    acumulador = Acumulador.objects.get(id=acu_id)

    if (acumulador.ip):
        IP = acumulador.ip
        RACK = acumulador.rack
        SLOT = acumulador.slot
        DB = acumulador.db

        plc = snap7.client.Client()
        plc.connect(IP, RACK, SLOT)
        print(acumulador)
        from_PLC = plc.db_read(DB,0,FIN_FLEJES) #589)
        ultimo_fleje = leerFlejePLC(from_PLC,0)
        fleje_actual = leerFlejePLC(from_PLC,FLEJE_ACTUAL)
        nFlejesPLC, FIFO_PLC = leerFIFO_FlejePLC(from_PLC, FIFO_POS)
        plc_status = {
            'ultimo_fleje': ultimo_fleje,
            'fleje_actual': fleje_actual,
            'nFlejesFIFO': nFlejesPLC,
            'fifo': FIFO_PLC
            
        }
    else:
        plc_status = {}

    return Response(plc_status)

def asignar_tubos_por_paquete(paquete):
    print(f'Asignar tubos al paquete {paquete.xDescripcion}')
    of_paquete = paquete.xIdOF
    codigo = paquete.xIdArticulo[0:12]
    largo = float(paquete.xIdArticulo[12:])
    xNTubos = paquete.xNTubos

    fifo_tubos = Tubos.objects.filter(
                IdArticulo=codigo,
                fleje__of=of_paquete, 
                n_tubos__gt=F('cantidad_asignada'),
                largo__range=(largo, largo + 20)
                ).order_by('fecha_entrada')
    
    tubos_por_asignar = 0
    for t in fifo_tubos:
        tubos_por_asignar += t.cantidad_pendiente
    if tubos_por_asignar == 0:
        print(f'No hay tubos con el mismo material y calidad ...')
        fifo_tubos = (Tubos.objects
            .annotate(
                forma=Substr('IdArticulo', 1, 1),
                dimensiones=Substr('IdArticulo', 4, 9),
            )
            .filter(
                forma=codigo[0],
                dimensiones=codigo[-9:],
                fleje__of=of_paquete,
                n_tubos__gt=F('cantidad_asignada'),
                largo__range=(largo, largo + 20)
            )
            .order_by('fecha_entrada'))
        for t in fifo_tubos:
            tubos_por_asignar += t.cantidad_pendiente
        print(f'Tubos sin material calidad {tubos_por_asignar}')
    print(f'Tubos por asignar {tubos_por_asignar}')
    if tubos_por_asignar >= (xNTubos*0.5):
        print(f'Hay tubos!!!!')

        if isinstance(paquete, PaquetePendiente):
            print(f'Paquete pendiente {paquete.xIdTubo}')
            paquete_registro =  Paquete.objects.get(xIdTubo=paquete.xIdTubo)
            paquete.delete()
        else:
            paquete_registro = paquete

        tubos_asignados = 0
        i = 0

        while (tubos_asignados < xNTubos and i < len(fifo_tubos)):
            tubo = fifo_tubos[i]
            if (tubo.cantidad_pendiente >= (xNTubos-tubos_asignados)):
                asignar = xNTubos-tubos_asignados
            else:
                asignar = tubo.cantidad_pendiente

            TubosPorPaquete.objects.create(
                tubo=tubo,
                paquete=paquete_registro,
                cantidad=asignar
            )
            tubos_asignados += asignar
            tubo.cantidad_asignada += asignar
            tubo.save()
            i += 1
    else:
        print('No hay tubos ...')
        paq = PaquetePendiente.objects.filter(xIdTubo=paquete.xIdTubo).first()
        if paq == None:
            print('Crear paquete pendiente ...')
            PaquetePendiente.objects.create(
                xIdTubo=paquete.xIdTubo,
                xIdAlmacen=paquete.xIdAlmacen,
                xIdArticulo=paquete.xIdArticulo,
                xIdOF=paquete.xIdOF,
                xIdPos=paquete.xIdPos,
                xIdLinea=paquete.xIdLinea,
                xIdPosLinea=paquete.xIdPosLinea,
                xDescripcion=paquete.xDescripcion,
                xPeso=paquete.xPeso,
                xNTubos=paquete.xNTubos,
                xFechaAlta=paquete.xFechaAlta,
            )

def trazabilidadPaquetes():
    # Comprobamos si hay paquetes pendiente e intentamos asignar tubos
    paquetes = PaquetePendiente.objects.all()
    for paquete in paquetes:
        asignar_tubos_por_paquete(paquete)

    # Buscamos nuevos paquetes
    conn_str = (
        "DRIVER={ODBC Driver 18 for SQL Server};"
        "SERVER=10.128.0.203;"
        "DATABASE=Produccion_BD;"
        "UID=reader;"
        "PWD=sololectura;"
        "TrustServerCertificate=yes;"
    )
    consultaSQL =  """
        SELECT TOP (10) xIdTubo, xIdAlmacen, xIdArticulo, xIdOF, xIdPos, xIdLinea, xIdPosLinea, xDescripcion, xPeso, xNTubos, xFechaAlta 
        FROM imp.tb_tubo 
        WHERE (xIdTubo LIKE '%M' OR xIdTubo LIKE '%L' OR xIdTubo LIKE '%W') 
               AND (xIdAlmacen IN ('BOR', 'TUF', 'TUFM'))
               AND (xFechaAlta >= DATEADD(MINUTE, - 5, GETDATE()))
               AND (xFechaAlta <= GETDATE()) 
        ORDER BY xFechaAlta
    """
    lectura_ProduccionDB_OK = True

    try:
        # Leer paquetes de producción DB fabricados en los últimos 10 minutos
        if DEBUG:
            conexion = pyodbc.connect('DRIVER={SQL Server}; SERVER=10.128.0.203;DATABASE=Produccion_BD;UID=reader;PWD=sololectura')
        else:
            conexion = pyodbc.connect(conn_str)
        cursor = conexion.cursor()
        cursor.execute(consultaSQL)
        datos = cursor.fetchall()
        paquetes = []
        for dato in datos:
            f = {
                'xIdTubo': dato[0],
                'xIdAlmacen': dato[1],
                'xIdArticulo': dato[2],
                'xIdOF': dato[3],
                'xIdPos': dato[4],
                'xIdLinea': dato[5],
                'xIdPosLinea': dato[6],
                'xDescripcion': dato[7],
                'xPeso': dato[8],
                'xNTubos': dato[9],
                'xFechaAlta': dato[10]
            }
            paquetes.append(f)

        print(f'{len(paquetes)} paquetes a procesar')

        for paquete in paquetes:
            xIdTubo = paquete['xIdTubo']
            of_paquete = paquete['xIdOF']
            codigo = paquete['xIdArticulo'][0:12]
            xIdPos = paquete['xIdPos']
            xIdArticulo = paquete['xIdArticulo']
            largo = float(paquete['xIdArticulo'][12:])
            xNTubos = paquete['xNTubos']
            xDescripcion = paquete['xDescripcion']

            paq = Paquete.objects.filter(xIdTubo=xIdTubo).first()
            if paq: 
                print(f'El paquete {codigo} ya ha sido procesado ...')
                continue
            else: # Si el paquete no existe
                # Si el paquete no es el primero de la OF buscamos si el anterior se ha procesado
                paquete_anterior = Paquete.objects.filter(xIdPos=paquete['xIdPos']-1, xIdOF=of_paquete).first()

                if (xIdPos == 1 or paquete_anterior):
                    # Ver cuantos tubos hay por asignar en la of acutal independientemente del codigo
                    # Lo hacemos sin codigo porque en los cambios parciales hasta que se informa de la parada los tubos no tienen IdArticulo o lo tienen equivocado
                    resultado = Tubos.objects.filter(
                        fleje__of=of_paquete, 
                        n_tubos__gt=F('cantidad_asignada'),
                        largo__range=(largo, largo + 20)
                    ).aggregate(
                        total=Sum('n_tubos')
                    )
                    total_tubos_fifo = resultado['total'] or 0
                    if total_tubos_fifo >= xNTubos*0.8:
                        print('Creamos nuevo paquete consecutivo ...')
                        nuevo_paquete = Paquete.objects.create(**paquete) # Creamos el paquete
                        asignar_tubos_por_paquete(nuevo_paquete)
                   
                else: 
                    # Inicializar paquetes a procesar
                    # Buscamos paquetes de la misma of con el mismo xIdArticulo ordenados por xfechaAlta
                    print(f'Inicializar trazabilidad paquetes')
                    consultaSQL = """
                        SELECT xIdTubo, xIdAlmacen, xIdArticulo, xIdOF, xIdPos, xIdLinea, xIdPosLinea, xDescripcion, xPeso, xNTubos, xFechaAlta
                        FROM imp.tb_tubo
                        WHERE xIdOF = ? and xIdArticulo = ?
                        ORDER BY xFechaAlta
                    """
                    cursor.execute(consultaSQL, of_paquete, xIdArticulo)
                    datos = cursor.fetchall()
                    paquetes_a_procesar = []
                    for dato in datos:
                        f = {
                            'xIdTubo': dato[0],
                            'xIdAlmacen': dato[1],
                            'xIdArticulo': dato[2],
                            'xIdOF': dato[3],
                            'xIdPos': dato[4],
                            'xIdLinea': dato[5],
                            'xIdPosLinea': dato[6],
                            'xDescripcion': dato[7],
                            'xPeso': dato[8],
                            'xNTubos': dato[9],
                            'xFechaAlta': dato[10]
                        }
                        paquetes_a_procesar.append(f)

                    # Ver cuantos tubos hay por asignar
                    resultado = Tubos.objects.filter(
                        IdArticulo=codigo,
                        fleje__of=of_paquete, 
                        n_tubos__gt=F('cantidad_asignada'),
                        largo__range=(largo, largo + 20)
                    ).aggregate(
                        total=Sum('n_tubos')
                    )
                    total_tubos_fifo = resultado['total'] or 0

                    total_tubos_paquetes = 0
                    for bundle in paquetes_a_procesar:
                        total_tubos_paquetes += bundle['xNTubos']

                    print(f'Total tubos {total_tubos_fifo} Total tubos paquetes {total_tubos_paquetes}')

                    if total_tubos_fifo > total_tubos_paquetes:
                        print(f'Inicializar listado de paquetes ...')
                        for p_a_procesar in paquetes_a_procesar:
                            bundle = Paquete.objects.create(**p_a_procesar) # Creamos el paquete
                            asignar_tubos_por_paquete(bundle)
                    else:
                        print(f'faltan tubos para inicializar {xDescripcion} tubos {xNTubos} codigo {xIdArticulo}')

    except Exception as Ex:
        lectura_ProduccionDB_OK = False
        print(Ex)

    finally:
        if lectura_ProduccionDB_OK:
            conexion.close()
            print('Conexion cerrada')
        else:
            print('Error de lectura en produccionDB ...')

@api_view(['GET'])
def trazabilidadTubosPaquetes(request):

    of = request.GET.get('of')
    print(f'of: {of}')

    resumen_tubos = list(
        Tubos.objects
        .filter(fleje__of=of, n_tubos__gt=0)
        .values(
            'IdArticulo',
            'largo',
            'dim1',
            'dim2',
            'fleje__IdArticulo'
        )
        .annotate(
            tubo_id=Max('id'),
            total_tubos=Sum('n_tubos'),
            total_asignados=Sum('cantidad_asignada'),
            fecha_entrada=Min('fecha_entrada'),
            fecha_salida=Max('fecha_salida')
        )
        .annotate(
            total_pendientes=F('total_tubos') - F('total_asignados')
        )
        .order_by('-fecha_entrada')
    )

    tubos_obj = {
        t.id: t
        for t in Tubos.objects.filter(
            id__in=[g['tubo_id'] for g in resumen_tubos]
        ).select_related('fleje')
    }

    for grupo in resumen_tubos:
        grupo['descripcion'] = tubos_obj[grupo['tubo_id']].descripcion()

    # 1. Suma limpia de paquetes (sin JOIN)
    paquetes_qs = (
        Paquete.objects.filter(xIdOF=of)
        .values(
            'xIdArticulo', 
            'xDescripcion'
        )
        .annotate(
            total_tubos=Sum('xNTubos'),
            fecha_entrada=Min('xFechaAlta')
        )
        .order_by('-fecha_entrada')
    )

    # 2. Suma de tubos asignados agrupada por artículo y descripción
    asignados_qs = (
        Paquete.objects.filter(xIdOF=of)
        .values('xIdArticulo', 'xDescripcion')
        .annotate(total_asignados=Sum('tubos_por_paquete__cantidad'))
    )

    # Diccionario de búsqueda rápida: {(xIdArticulo, xDescripcion): total_asignados}
    mapa_asignados = {
        (item['xIdArticulo'], item['xDescripcion']): item['total_asignados'] or 0
        for item in asignados_qs
    }

    # 3. Combinar resultados
    resumen_paquetes = [
        {
            **p,
            'total_asignados': mapa_asignados.get((p['xIdArticulo'], p['xDescripcion']), 0),
        }
        for p in paquetes_qs
    ]

    datos = {
        'resumen_tubos': resumen_tubos,
        'resumen_paquetes': resumen_paquetes
    }

    return Response(datos)

@api_view(['GET'])
def testhoratubos(request):
    N_of = request.GET.get('of')

    of = OF.objects.filter(numero=N_of).last()
    if of is None:
        return Response({'error': 'No se encontró la orden de fabricación'}, status=404)

    print(f'Orden de fabricación: {of.numero}, Grupo: {of.grupo}, Inicio: {of.inicio}, Fin: {of.fin}')

    montajes = Montaje.objects.filter(of=of).order_by('inicio')
    for montaje in montajes:    
        print(f'Montaje: {montaje.xIdMontaje}, Inicio: {montaje.inicio}, Fin: {montaje.fin}')

    for montaje in montajes:
        inicio = montaje.inicio
        fin = montaje.fin if montaje.fin else timezone.now()
        print(f'Tubos del montaje {montaje.xIdMontaje}')
        tubos = Tubos.objects.filter(montaje=montaje).order_by('fecha_entrada')
        for tubo in tubos:
            print(f'Tubo: {tubo.id}, Fecha de entrada: {tubo.fecha_entrada}, Fecha de salida: {tubo.fecha_salida}, OF: {tubo.fleje.of}, Largo: {tubo.largo}, Dimensiones: {tubo.dim1}x{tubo.dim2}, Cantidad: {tubo.n_tubos}')
        print(f'Total de tubos en el montaje {montaje.xIdMontaje}: {tubos.count()}')

        print(f'TUbos entre {inicio} y {fin}')
        tubos = Tubos.objects.filter(fecha_entrada__gte=inicio, fecha_entrada__lte=fin, fleje__of=of).order_by('fecha_entrada')
        for tubo in tubos:
            print(f'Tubo: {tubo.id}, Fecha de entrada: {tubo.fecha_entrada}, Fecha de salida: {tubo.fecha_salida}, OF: {tubo.fleje.of}, Largo: {tubo.largo}, Dimensiones: {tubo.dim1}x{tubo.dim2}, Cantidad: {tubo.n_tubos}')   
        print(f'Total de tubos entre {inicio} y {fin}: {tubos.count()}')


    # siguiente_cambio = (
    #     Parada.objects
    #     .filter(
    #         codigo__tipo__nombre='Cambio',
    #         zona=montaje.of.zona
    #     )
    #     .exclude(id=primera_id)
    #     .annotate(inicio_min=Min('periodos__inicio'))
    #     .filter(inicio_min__gt=hora_inicio_cambio)
    #     .order_by('inicio_min')
    #     .first()
    # )


    return HttpResponse(status=200)

