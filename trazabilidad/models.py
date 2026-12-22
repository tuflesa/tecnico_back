from django.db import models
from estructura.models import Zona

class Forma(models.Model):
    codigo_forma = models.CharField(max_length=1, primary_key=True)
    descripcion = models.CharField(max_length=15)
    abreviatura = models.CharField(max_length=8)

    def __str__(self):
        return f"{self.codigo_forma} - {self.descripcion}"

class Acumulador(models.Model):
    nombre = models.CharField(max_length=50)
    zona = models.ForeignKey(Zona, on_delete=models.CASCADE)
    maquina_siglas = models.CharField(max_length=4, null=True, blank=True)
    maquila_siglas = models.CharField(max_length=4, null=True, blank=True)
    of_activa = models.CharField(max_length=8, null=True, blank=True)
    n_bobina_activa = models.IntegerField(null=True, blank=True)
    n_bobina_ultima = models.IntegerField(null=True, blank=True)
    ip = models.CharField(max_length=20, null=True, blank=True)
    rack = models.IntegerField(null=True, blank=True)
    slot = models.IntegerField(null=True, blank=True)
    db = models.IntegerField(null=True, blank=True)

    def __str__(self):
        return self.nombre

class OF(models.Model):
    numero = models.CharField(max_length=8)
    zona = models.ForeignKey(Zona, on_delete=models.CASCADE, null=True)
    inicio = models.DateTimeField()
    fin = models.DateTimeField(null=True, blank=True)
    grupo = models.CharField(max_length=3, null=True, blank=True)

    def __str__(self):
        return self.numero
    
class Montaje(models.Model):
    xIdMontaje = models.CharField(max_length=7)
    of = models.ForeignKey(OF, on_delete=models.CASCADE, related_name='montajes')
    inicio = models.DateTimeField()
    fin = models.DateTimeField(null=True, blank=True)

# Registra todos los flejes que entran en los acumuladores    
class Flejes(models.Model):
    pos = models.IntegerField()
    idProduccion = models.CharField(max_length=10)
    IdArticulo = models.CharField(max_length=12)
    peso = models.IntegerField()
    of = models.CharField(max_length=8)
    maquina_siglas = models.CharField(max_length=4)
    descripcion = models.CharField(max_length=50)
    acumulador = models.ForeignKey(Acumulador, on_delete=models.CASCADE, related_name='flejes')
    metros_medido = models.FloatField(default=0) # Metros medidos a la entrada de máquina
    metros_salida = models.FloatField(default=0) # Metros medidos a la salida de la sierra volante
    fecha_entrada = models.DateField(blank=True, null=True)
    hora_entrada = models.TimeField(blank=True, null=True)
    fecha_salida = models.DateField(blank=True, null=True)
    hora_salida = models.TimeField(blank=True, null=True)
    finalizada = models.BooleanField(default=False)
    orden = models.ForeignKey(OF, on_delete=models.SET_NULL, null=True, blank=True, related_name='flejes')

    def ancho(self):
        return int(self.IdArticulo[6:-3])
    
    def espesor(self):
        return float(self.IdArticulo[9:])/10.0
    
    def calidadSTR(self):
        array = self.descripcion.split()
        return array[1]
    
    def metros_teorico(self):
        metros = (self.peso *1000) / (self.espesor() * self.ancho() * 7.85)
        return metros
    
    def metros_tubo(self): # Metros de tubos buenos
        metros = 0
        for tubo in self.tubos.all():
            metros += tubo.n_tubos * tubo.largo/1000
        return metros
    
    def __str__(self):
        return str(self.pos) + ' - ' + self.descripcion

class Tubos(models.Model):
    n_tubos = models.IntegerField(default=0)
    largo = models.FloatField()
    fleje = models.ForeignKey(Flejes, on_delete=models.CASCADE, related_name='tubos')
    dim1 = models.FloatField(null=True, blank=True) # 0 si el tubo es redondo, ancho en cuadrado o rectangular
    dim2 = models.FloatField(null=True, blank=True) # diametro si es redondo, alto si es cuadrado o rectangular
    fecha_entrada = models.DateTimeField(blank=True, null=True)
    fecha_salida = models.DateTimeField(blank=True, null=True)
    montaje = models.ForeignKey(Montaje, on_delete=models.SET_NULL, null=True, blank=True, related_name='tubos')
    IdArticulo = models.CharField(max_length=17, editable=False, null=True, blank=True)
    cantidad_asignada = models.IntegerField(default=0)
    @property
    def cantidad_pendiente(self):
        return self.n_tubos - self.cantidad_asignada

    def xIdArticulo(self):
        if (self.montaje):
            forma = self.montaje.xIdMontaje[0]
            material = self.fleje.IdArticulo[1]
            calidad = self.fleje.IdArticulo[2]
            dim1 = self.montaje.xIdMontaje[1:4]
            dim2 = self.montaje.xIdMontaje[4:7]
            espesor =  self.fleje.IdArticulo[9:]
            # largo = f"{self.largo:.0f}".zfill(5)
            return forma + material + calidad + dim1 + dim2 + espesor# + largo
        else:
            return None

    def save(self, *args, **kwargs):
        self.IdArticulo = self.xIdArticulo()
        super().save(*args, **kwargs)

    def descripcion(self):
        if self.IdArticulo:
            diametro = self.IdArticulo[6:9]
            dim1 = self.IdArticulo[3:6]
            dim2 = self.IdArticulo[6:9]

            if self.IdArticulo[0] == '2': # Tubo redondo
                texto = 'Red.  Ø ' + diametro
            elif self.IdArticulo[0] == '4': # Tubo cuadrado
                texto = 'Cuad. ' + dim1 + ' x ' + dim2
            elif self.IdArticulo[0] == '5': # Tubo rectangular
                texto = 'Rect. ' + dim1 + ' x ' + dim2
            elif self.IdArticulo[0] == '3': # Oval
                texto = 'Oval. ' + dim1 + ' x ' + dim2
            elif self.IdArticulo[0] == '6': # Perfil
                texto = 'Perfil. ' + dim1 + 'x' + dim2
            else:
                texto = 'Desconocido'

            # Espesor
            espesor = float(self.IdArticulo[9:])/10.0
            # Calidad 0 frio, 2 Caliente, 3 Decapado, 4 Inox, 5 Estructural, 6 Alu, 7 Galva, 9 Perforado, M Galva ZM, V Galva, X Galva, Y Galva
            if self.IdArticulo[1] == '0': # Laminado en frio
                calidad = 'Frio'                
            elif self.IdArticulo[1] == '2': # Laminado en caliente
                calidad = 'Caliente'    
            elif self.IdArticulo[1] == '3': # Decapado
                calidad = 'Dec.'        
            elif self.IdArticulo[1] == '4': # Inox
                calidad = 'Inox'    
            elif self.IdArticulo[1] == '5': # Estructural
                calidad = 'Estructural' 
            elif self.IdArticulo[1] == '6': # Aluminio
                calidad = 'Aluminio'    
            elif self.IdArticulo[1] == '7': # Galvanizado
                calidad = 'Galvanizado' 
            elif self.IdArticulo[1] == '9': # Perforado
                calidad = 'Perforado'
            elif self.IdArticulo[1] == 'M': # Galvanizado ZM
                calidad = 'Galvanizado ZM'
            elif self.IdArticulo[1] == 'V': # Galvanizado
                calidad = 'Galvanizado' 
            elif self.IdArticulo[1] == 'X': # Galvanizado
                calidad = 'Galvanizado' 
            elif self.IdArticulo[1] == 'Y': # Galvanizado
                calidad = 'Galvanizado'
            else:
                calidad = 'Desconocida'

            # largo
            largo = self.largo

            texto += ' x ' + f"{espesor:.1f}" + ' - ' + calidad  + ' x ' + f"{largo:.0f}"

            return texto
        
        else:
            if (self.dim2):
                if self.dim1 == 0: #Tubo redondo
                    tipo_tubo = 'Red. ' + f"{self.dim2:.1f}"
                else: # Tubo cuadrado o rectangular
                    if (self.dim1 == self.dim2): # Cuadrado
                        tipo_tubo = 'Cuad. ' + f"{self.dim1:.1f}" + 'x' + f"{self.dim2:.1f}"
                    else:
                        tipo_tubo = 'Rect. ' + f"{self.dim1:.1f}" + 'x' + f"{self.dim2:.1f}"

                return tipo_tubo + 'x' + str(self.fleje.espesor()) + ' - ' + self.fleje.calidadSTR()  + ' x ' + f"{self.largo:.0f}"
            else:
                return 'Tubo sin dimensiones'
    
    def __str__(self):
        return self.descripcion()

class Paquete(models.Model):
    xIdTubo = models.CharField(max_length=10)
    xIdAlmacen = models.CharField(max_length=5)
    xIdArticulo = models.CharField(max_length=17)
    xIdOF = models.CharField(max_length=8)
    xIdPos = models.IntegerField()
    xIdLinea = models.IntegerField()
    xIdPosLinea = models.IntegerField()
    xDescripcion = models.CharField(max_length=40)
    xPeso = models.FloatField()
    xNTubos = models.IntegerField()
    xFechaAlta = models.DateTimeField()

    def __str__(self):
        return self.xIdTubo + ' - ' + self.xDescripcion

class PaquetePendiente(models.Model):
    xIdTubo = models.CharField(max_length=10)
    xIdAlmacen = models.CharField(max_length=5)
    xIdArticulo = models.CharField(max_length=17)
    xIdOF = models.CharField(max_length=8)
    xIdPos = models.IntegerField()
    xIdLinea = models.IntegerField()
    xIdPosLinea = models.IntegerField()
    xDescripcion = models.CharField(max_length=40)
    xPeso = models.FloatField()
    xNTubos = models.IntegerField()
    xFechaAlta = models.DateTimeField()

    def __str__(self):
        return self.xIdTubo + ' - ' + self.xDescripcion

class TubosPorPaquete(models.Model):
    tubo = models.ForeignKey(Tubos, on_delete=models.CASCADE)
    paquete = models.ForeignKey(Paquete, on_delete=models.CASCADE, related_name='tubos_por_paquete')
    cantidad = models.PositiveIntegerField()

    class Meta:
        unique_together = ('tubo', 'paquete')
