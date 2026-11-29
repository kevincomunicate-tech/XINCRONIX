import os

from django import forms
from django.core.exceptions import ValidationError
from django.db import models

from cuentas.forms import CampoFecha, CampoFechaHora, FormularioBootstrap
from comunicacion.models import EventoCalendario
from cuentas.models import Usuario

from .models import Correccion, DocumentoProyecto, Etiqueta, Evento, InvitacionProyecto, Proyecto, ProyectoMiembro, Tarea


class OrientacionProyectoForm(FormularioBootstrap, forms.Form):
    """Primera pantalla opcional: da contexto sin bloquear la creación."""

    finalidad = forms.ChoiceField(label="¿Para qué es este proyecto?", choices=[("", "Prefiero omitirlo")] + list(Proyecto.Finalidad.choices), required=False)
    metodologia = forms.ChoiceField(label="¿Cómo quieres trabajar?", choices=[("", "Prefiero decidir después")] + list(Proyecto.Metodologia.choices), required=False)
    modalidad = forms.ChoiceField(label="¿Trabajarás solo o en grupo?", choices=[("", "Aún no lo sé")] + list(Proyecto.Modalidad.choices), required=False)
    contexto_educativo = forms.CharField(label="Curso, institución o reto (opcional)", max_length=180, required=False)
    supervisor_email = forms.EmailField(label="Correo del supervisor (opcional)", required=False)


def campo_url_https(campo_modelo, **kwargs):
    """Si escriben "github.com/equipo/repo" sin esquema, se completa con https://.

    Django 6.0 hará esto por defecto; así el comportamiento ya queda fijo y
    desaparece la advertencia RemovedInDjango60Warning.
    """
    if isinstance(campo_modelo, models.URLField):
        kwargs.setdefault("assume_scheme", "https")
    return campo_modelo.formfield(**kwargs)


class ProyectoForm(FormularioBootstrap, forms.ModelForm):
    class Meta:
        model = Proyecto
        formfield_callback = campo_url_https
        fields = ["nombre", "descripcion", "tecnologia", "repositorio_url", "estado", "fecha_inicio", "fecha_fin", "supervisor"]
        labels = {"repositorio_url": "Repositorio o demo", "supervisor": "Supervisor"}
        widgets = {"descripcion": forms.Textarea(attrs={"rows": 4}), "fecha_inicio": CampoFecha(), "fecha_fin": CampoFecha()}

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields["supervisor"].queryset = Usuario.objects.filter(rol=Usuario.Rol.SUPERVISOR, is_active=True).order_by("first_name", "email")
        self.fields["supervisor"].required = False


class ProyectoLiderForm(ProyectoForm):
    """Lo que solo decide el líder: si el proyecto es individual o grupal, y si es público o privado."""

    class Meta(ProyectoForm.Meta):
        fields = ProyectoForm.Meta.fields + ["modalidad", "visibilidad"]
        labels = {**ProyectoForm.Meta.labels, "modalidad": "¿Trabajas solo o en grupo?", "visibilidad": "Visibilidad"}


class InvitacionForm(FormularioBootstrap, forms.ModelForm):
    class Meta:
        model = InvitacionProyecto
        fields = ["email", "rol"]
        labels = {"email": "Correo de la persona invitada", "rol": "Acceso"}

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        # Nadie puede invitar como líder: solo editor o lector. El líder es quien creó el proyecto.
        roles_invitables = {ProyectoMiembro.Rol.EDITOR, ProyectoMiembro.Rol.LECTOR}
        self.fields["rol"].choices = [(v, t) for v, t in ProyectoMiembro.Rol.choices if v in roles_invitables]

    def clean_email(self):
        return self.cleaned_data["email"].strip().lower()


class TareaForm(FormularioBootstrap, forms.ModelForm):
    class Meta:
        model = Tarea
        fields = ["titulo", "descripcion", "tipo", "estado", "prioridad", "fecha_vencimiento", "asignado_a",
                  "estimacion", "etiquetas", "bloqueada"]
        labels = {"asignado_a": "Responsable", "fecha_vencimiento": "Fecha límite", "bloqueada": "Bloqueada"}
        widgets = {"descripcion": forms.Textarea(attrs={"rows": 3}), "fecha_vencimiento": CampoFecha(),
                   "etiquetas": forms.SelectMultiple(attrs={"size": 4}),
                   "estimacion": forms.NumberInput(attrs={"min": 0, "max": 100, "placeholder": "Ej.: 3"})}

    def __init__(self, *args, proyecto, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields["asignado_a"].queryset = proyecto.personas().order_by("first_name", "email")
        self.fields["asignado_a"].required = False
        self.fields["etiquetas"].queryset = proyecto.etiquetas.all()
        self.fields["etiquetas"].required = False
        self.fields["etiquetas"].help_text = "Ctrl/Cmd + clic para elegir varias. Se crean desde el tablero."
        # Los campos nuevos son opcionales: quien no los envíe obtiene los valores por defecto.
        self.fields["tipo"].required = False

    def clean_tipo(self):
        return self.cleaned_data.get("tipo") or Tarea.Tipo.TAREA


class TareaRapidaForm(forms.Form):
    """Crear una tarea escribiendo solo el título, directo en una columna del tablero."""

    titulo = forms.CharField(max_length=200)
    estado = forms.ChoiceField(choices=Tarea.Estado.choices)

    def clean_titulo(self):
        titulo = self.cleaned_data["titulo"].strip()
        if not titulo:
            raise ValidationError("Escribe un título.")
        return titulo


class EtiquetaForm(FormularioBootstrap, forms.ModelForm):
    class Meta:
        model = Etiqueta
        fields = ["nombre", "color"]

    def __init__(self, *args, proyecto, **kwargs):
        super().__init__(*args, **kwargs)
        self.proyecto = proyecto

    def clean_nombre(self):
        nombre = " ".join(self.cleaned_data["nombre"].split())
        if not nombre:
            raise ValidationError("Escribe un nombre.")
        if self.proyecto.etiquetas.filter(nombre__iexact=nombre).exclude(pk=self.instance.pk).exists():
            raise ValidationError("Ya existe una etiqueta con ese nombre.")
        return nombre


class ComentarioTareaForm(forms.Form):
    contenido = forms.CharField(max_length=4000, widget=forms.Textarea(attrs={"rows": 3, "class": "form-control", "placeholder": "Escribe un comentario…"}))

    def clean_contenido(self):
        contenido = self.cleaned_data["contenido"].strip()
        if not contenido:
            raise ValidationError("El comentario no puede estar vacío.")
        return contenido


class ChecklistForm(forms.Form):
    texto = forms.CharField(max_length=200)

    def clean_texto(self):
        texto = self.cleaned_data["texto"].strip()
        if not texto:
            raise ValidationError("Escribe la subtarea.")
        return texto


class LimitesWipForm(forms.Form):
    """Límite de tareas por columna (0 o vacío = sin límite)."""

    def __init__(self, *args, proyecto, **kwargs):
        super().__init__(*args, **kwargs)
        for estado, etiqueta in Tarea.Estado.choices:
            if estado == Tarea.Estado.HECHA:
                continue  # limitar lo terminado no tiene sentido
            self.fields[estado] = forms.IntegerField(
                label=etiqueta, min_value=0, max_value=99, required=False, initial=proyecto.limite_wip(estado),
                widget=forms.NumberInput(attrs={"class": "form-control form-control-sm", "placeholder": "Sin límite"}))

    def limites(self):
        return {estado: valor for estado, valor in self.cleaned_data.items() if valor}


class EventoForm(FormularioBootstrap, forms.ModelForm):
    class Meta:
        model = Evento
        fields = ["titulo", "tipo", "inicia_en", "termina_en", "todo_el_dia", "enlace", "descripcion"]
        formfield_callback = campo_url_https
        widgets = {"descripcion": forms.Textarea(attrs={"rows": 2}), "inicia_en": CampoFechaHora(), "termina_en": CampoFechaHora(),
                   "enlace": forms.URLInput(attrs={"placeholder": "https://meet.jit.si/… (opcional)"})}

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields["tipo"].required = False

    def clean_tipo(self):
        return self.cleaned_data.get("tipo") or Evento.Tipo.OTRO


class NotaCalendarioForm(FormularioBootstrap, forms.ModelForm):
    """Nota personal en «Mi calendario» (solo la ve su dueño)."""

    class Meta:
        model = EventoCalendario
        fields = ["fecha_evento", "nota"]
        labels = {"fecha_evento": "Fecha y hora", "nota": "Nota"}
        widgets = {"fecha_evento": CampoFechaHora(), "nota": forms.Textarea(attrs={"rows": 2, "maxlength": 500})}

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields["nota"].required = True

    def clean_nota(self):
        nota = self.cleaned_data["nota"].strip()[:500]
        if not nota:
            raise ValidationError("Escribe la nota.")
        return nota


# Tipos y tamaño permitidos para documentos del proyecto. Nada ejecutable ni HTML:
# un .html o .js subido podría ejecutarse en el navegador de quien lo abra.
EXTENSIONES_DOCUMENTO = {".pdf", ".doc", ".docx", ".ppt", ".pptx", ".xls", ".xlsx",
                         ".txt", ".md", ".csv", ".png", ".jpg", ".jpeg", ".zip"}
TAMANO_MAXIMO_DOCUMENTO = 10 * 1024 * 1024  # 10 MB


class DocumentoForm(FormularioBootstrap, forms.ModelForm):
    class Meta:
        model = DocumentoProyecto
        fields = ["nombre", "archivo"]

    def clean_archivo(self):
        archivo = self.cleaned_data["archivo"]
        extension = os.path.splitext(archivo.name)[1].lower()
        if extension not in EXTENSIONES_DOCUMENTO:
            raise ValidationError("Tipo de archivo no permitido. Usa PDF, Office, texto, imagen o ZIP.")
        if archivo.size > TAMANO_MAXIMO_DOCUMENTO:
            raise ValidationError("El archivo supera el máximo de 10 MB.")
        return archivo


class CorreccionForm(FormularioBootstrap, forms.ModelForm):
    class Meta:
        model = Correccion
        fields = ["tarea", "comentario", "sugerencia_calificacion"]
        labels = {"sugerencia_calificacion": "Calificación sugerida (solo referencia)"}
        widgets = {"comentario": forms.Textarea(attrs={"rows": 3})}

    def __init__(self, *args, proyecto, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields["tarea"].queryset = proyecto.tareas.all()
        self.fields["tarea"].required = False


class RenombrarChatForm(FormularioBootstrap, forms.Form):
    titulo = forms.CharField(label="Título", max_length=100)


class PreguntaAsistenteForm(forms.Form):
    """Pregunta para el asistente IA del proyecto (Gemini)."""

    pregunta = forms.CharField(
        label="Tu pregunta",
        max_length=1000,
        widget=forms.Textarea(attrs={"rows": 3, "class": "form-control", "placeholder": "Ej.: ¿qué tareas debería priorizar esta semana?"}),
        error_messages={"required": "Escribe una pregunta.", "max_length": "La pregunta puede tener hasta 1000 caracteres."},
    )

    def clean_pregunta(self):
        pregunta = self.cleaned_data["pregunta"].strip()
        if not pregunta:
            raise forms.ValidationError("Escribe una pregunta.")
        return pregunta
