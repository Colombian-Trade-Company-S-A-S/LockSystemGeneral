import ipaddress

from django.utils import timezone
from rest_framework import serializers

from empresas.models import ApiKey, Empresa, separar_ips

NOMBRE_API_KEY_MAX = ApiKey._meta.get_field('nombre').max_length  # 100
IPS_MAX_ENTRADAS = 20
IPS_MAX_CARACTERES = 1000
MENSAJE_NOMBRE_API_KEY = 'Ponle un nombre para identificar al integrador.'


class EmpresaSerializer(serializers.ModelSerializer):
    """Empresa + cuántos usuarios y televisores tiene (los anota la vista)."""

    usuarios = serializers.IntegerField(source='usuarios_count', read_only=True)
    televisores = serializers.IntegerField(source='televisores_count', read_only=True)

    class Meta:
        model = Empresa
        fields = ['id', 'nombre', 'nit', 'activa', 'creado', 'usuarios', 'televisores']
        read_only_fields = ['id', 'creado']

    def validate_nombre(self, value: str) -> str:
        value = value.strip()
        if not value:
            raise serializers.ValidationError('El nombre es obligatorio.')
        qs = Empresa.objects.filter(nombre__iexact=value)
        if self.instance:
            qs = qs.exclude(pk=self.instance.pk)
        if qs.exists():
            raise serializers.ValidationError('Ya existe una empresa con este nombre.')
        return value


class EmpresaBreveSerializer(serializers.ModelSerializer):
    """Empresa tal como se anida en el perfil del usuario."""

    class Meta:
        model = Empresa
        fields = ['id', 'nombre']
        read_only_fields = fields


class ApiKeyCrearSerializer(serializers.Serializer):
    """Entrada de creación de una API-key.

    Hallazgos QA EXUS de Claro: un nombre de más de 100 caracteres llegaba a la
    base y reventaba con un 500 sin mensaje (el diálogo se quedaba callado), y
    la lista de IPs guardaba cualquier texto.
    """

    nombre = serializers.CharField(
        max_length=NOMBRE_API_KEY_MAX,
        error_messages={
            'required': MENSAJE_NOMBRE_API_KEY,
            'blank': MENSAJE_NOMBRE_API_KEY,
            'null': MENSAJE_NOMBRE_API_KEY,
            'max_length': f'El nombre no puede superar {NOMBRE_API_KEY_MAX} caracteres.',
        },
    )
    ips_permitidas = serializers.CharField(
        allow_blank=True,
        default='',
        max_length=IPS_MAX_CARACTERES,
        error_messages={
            'max_length': f'La lista de IPs no puede superar {IPS_MAX_CARACTERES} caracteres.',
        },
    )
    # Fecha, no fecha-hora: la clave caduca a las 00:00 de ese día, hora local.
    expira = serializers.DateField(
        required=False,
        allow_null=True,
        error_messages={'invalid': 'La fecha de caducidad no es válida.'},
    )

    def validate_ips_permitidas(self, value: str) -> str:
        """Cada entrada tiene que ser una IP o un rango CIDR, IPv4 o IPv6.

        `ApiKey.ip_permitida` ya ignoraba las entradas mal escritas (nunca
        abrían el acceso), pero quien la creaba creía haber restringido la clave
        y en realidad la dejaba igual que antes.
        """
        entradas = separar_ips(value)
        if len(entradas) > IPS_MAX_ENTRADAS:
            raise serializers.ValidationError(f'Máximo {IPS_MAX_ENTRADAS} IPs o rangos.')
        for entrada in entradas:
            try:
                ipaddress.ip_network(entrada, strict=False)
            except ValueError:
                muestra = entrada if len(entrada) <= 40 else f'{entrada[:40]}…'
                raise serializers.ValidationError(
                    f'«{muestra}» no es una IP ni un rango CIDR válido '
                    '(p. ej. 190.0.0.1 o 192.168.1.0/24).'
                ) from None
        return '\n'.join(entradas)

    def validate_expira(self, value):
        # Una clave que ya nace caducada no sirve para nada: mejor avisar.
        if value is not None and value <= timezone.localdate():
            raise serializers.ValidationError(
                'La fecha de caducidad tiene que ser posterior a hoy.'
            )
        return value


class ApiKeySerializer(serializers.ModelSerializer):
    """API-key SIN el secreto: es lo que se lista. La clave en claro solo se ve
    una vez, en la respuesta de creación (ver ApiKeyCreadaSerializer)."""

    class Meta:
        model = ApiKey
        fields = [
            'id', 'nombre', 'prefijo', 'activa',
            'ips_permitidas', 'expira',
            'creada', 'ultimo_uso',
        ]
        read_only_fields = fields


class ApiKeyCreadaSerializer(serializers.Serializer):
    """Respuesta de creación: incluye la clave en claro UNA sola vez."""

    id = serializers.UUIDField(read_only=True)
    nombre = serializers.CharField(read_only=True)
    prefijo = serializers.CharField(read_only=True)
    clave = serializers.CharField(read_only=True)
