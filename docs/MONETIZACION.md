# Plan de monetización y puesta en marcha

> Documento vivo. Última actualización: **2026-12-09**.
> Verificado contra la documentación oficial de cada plataforma (ver fuentes).

---

## 1. Punto de partida honesto

El código está listo y la licencia está elegida. Lo que **no** está resuelto es
el lado comercial, y ahí hay tres Truths que conviene mirar de frente:

### 1.1 El repo ya era público

Cuando se publicó bajo MIT (v0.1.0, hace unas horas) el repo quedó accesible.
Una licencia no des-publica código ya publicado. Hoy está bajo **AGPL-3.0-only**,
que es la mejor posición posible desde ese punto de partida: cierra el clonado
como SaaS sin perder visibilidad.

### 1.2 El límite real no es la licencia

Para clientes como talleres mecánicos o productoras, el código no es el
producto: el producto es "que funcione y que me lo instalen". Ninguna licencia
impide que un cliente te pague. Lo que la AGPL protege es el escenario
específico de **otro desarrollador** montando tu SaaS.

### 1.3 El cuello de botella real:ayudar al cliente a comprar

Venderse a pymes chilenas es trabajo comercial, no de código. El código ya no
es el cuello de botella; lo es conseguir los primeros 10 clientes y que no te
llamen por cualquier cosa.

---

## 2. Qué puedes cobrar bajo AGPL-3.0

| No puedes cobrar | Sí puedes cobrar |
|---|---|
| El derecho a instalar o ejecutar el software | Hosting gestionado (tu SaaS Pro) |
| "Quitar" la AGPL | Soporte, garantía, SLA |
| El derecho a modificar el código | Marca propia / white-label |
| | Trabajo a medida y consultoría |
| | Hosting gestionado de la instalación del cliente |
| | Contratos de reventa |

**Reformulación del producto self-hosted:**

> **Self-Hosted + Soporte + Garantía + White-label** (pago único)
> - Instalación en su servidor: gratis en licencia, assisted con guía y
>   configuración assisted si la quieres
> - Garantía y soporte por un período definido
> - Permiso de marca: usan su marca, no "GearStack"
> - Opción de contrato de reventa

El error original de la planificacion era vender "la licencia de instalación".
Bajo AGPL ese producto no existe: el derecho ya es de todos.

---

## 3. Arquitectura de precios recomendada

Pensada para clientes SMB chilenos con costo de soporte bajo.

| Plan | Precio | Qué incluye | Para qué |
|---|---|---|---|
| **Free** | $0 | Hospedado, 1 workspace, 30 ítems, export CSV | Adquisición y demo |
| **Pro** | $9.990 CLP/mes (anual $89.990) | Ítems ilimitados, 3 workspaces, soporte por email, CSV | El producto principal |
| **Pro Anual** | $89.990 CLP/año | Todo Pro, 2 meses gratis | Reduce churn y mejora caja |
| **Self-Hosted Pack** | USD 39–79 (pago único) | Instalación + 3 meses soporte + white-label | Clientes con servidor propio |
| **Estudio/Taller** | $19.990 CLP/mes | 5+ workspaces, usuarios múltiples, API, reportes | Cuentas grandes (futuro) |

**Por qué estos números:**

- El free tier de 30 ítems es el que ya implementaste y está bien calibrado:
  un taller con 30 herramientas ya tiene el problema, uno con 10 no.
- $9.990 CLP/mes ≈ USD 11. Es menos que una hora de mano de obra del
  cliente. La venta es "deja de perder la llave del taladro", no "software".
- **El plan anual importa más que el precio**: para un negocio chico, la
  fricción de "cancelar" es alta. Y para ti, cobrar por adelantado mejora el
  caixa y reduce el costo de soporte por cliente.
- El escalón Studio no existe todavía (no hay usuarios múltiples ni API).
  Ponlo en la landing como "próximamente" para medir interés, pero no lo
  vendas hasta que exista.

---

## 4. Pasarelas de pago: qué puedes usar desde Chile

Verificado en diciembre 2026. Esto cambió respecto de lo que asumía el plan
original y **cambia la implementación**.

### 4.1 Lo que queda descartado

| Pasarela | Estado para un desarrollador en Chile |
|---|---|
| **Lemon Squeezy** | **Cerró los registros el 16-11-2026** y deja de procesar pagos el **31-03-2027**. Solo sirve para tiendas ya abiertas. |
| **Stripe** | Chile no es país soportado para abrir cuenta de vendedor. |
| **Stripe Managed Payments** | 37–39 ubicaciones soportadas; **Chile está explícitamente fuera** (igual que Brasil, México, Argentina, Colombia). |

### 4.2 Lo que sí funciona

| Pasarela | Requisitos | Comisión | Suscripciones | Nota |
|---|---|---|---|---|
| **Flow.cl** | Cuenta + 18 años + cuenta bancaria + **inicio de actividades** | 3,19% + IVA (día hábil siguiente) o 2,89% + IVA (3er día) | Sí (cargo automático) | **Permite 2 a 12 cuotas sin interés**. |
| **Mercado Pago** | Cuenta vendedor + aplicación | 3,19% + IVA (inmediato) o 2,89% + IVA (10 días) | Sí (API) | Link de pago listo para usar por WhatsApp. |
| **Khipu** | Transferencia | 0,69% + IVA | No | El más barato, solo para transferencia. |
| **Paddle / Polar / Gumroad / Creem** | Venta de productos digitales | Variable | Variable | MoR: resuelven impuestos internationale. |

### 4.3 Recomendación

**Dos pasarelas, según el producto:**

1. **Flow.cl para el SaaS Pro en Chile.** Razones: cobro en CLP, cuotas sin
   interés (un taller puede pagar $9.990 en 3 cuotas de $3.330 en vez de todo
   junto, que es el argumento que más pesa en la decisión de compra de una
   pyme), y suscripción nativa.
2. **Gumroad o Paddle para la licencia self-hosted**, por tratarse de un
   producto digital de pago único dirigido a cliente.latinoamericano.
   **No Mercado Pago para esto**: MercadoPago no cubre mercados fuera de los
   7 países de su región.

### 4.4 Requisito previo que casi nadie menciona

> [!WARNING]
> **Desde el 1 de octubre de 2025** (Circular N°38 del SII, Ley 21.713) los
> operadores de medios de pago electrónico deben exigir **inicio de
> actividades** a quien contrate sus servicios para desarrollar una actividad
> económica. En la práctica **ya no existe pasarela donde puedas vender de
> forma habitual solo con tu RUT personal**.

Esto es una tarea administrativa real, con plazos del SII, que conviene
resolver **antes** de la puesta en marcha. Mientras tanto, el plan gratuito y
la demo siguen funcionando sin ella.

---

## 5. Cambios técnicos aplicados a esta estrategia

El webhook original apuntaba a Lemon Squeezy y Stripe, las dos plataformas que
**no puedes usar desde Chile**. Se reescribió para soportar las que sí:

| Proveedor | Autenticación de la notificación | Estado |
|---|---|---|
| `mercadopago` | HMAC-SHA256 sobre el manifiesto `id:...;request-id:...;ts:...;` (header `x-signature`) | Implementado y testeado |
| `flow` | Flow **no firma** el webhook: llega un `token` y hay que consultar el estado en la API de Flow | Implementado |
| `stripe` | `Stripe-Signature: t=..,v1=..` | Mantenido (para cuando tengas entidad elegible) |
| `lemonsqueezy` | HMAC-SHA256 hex del body (`X-Signature`) | Mantenido (tiendas existentes) |

Otros cambios:

- `BILLING_CHECKOUT_URL` ya no apunta a `/billing/upgrade/` por defecto (era un
  bucle: el botón "Activar Pro" se enlazaba a sí mismo). Ahora el botón aparece
  deshabilitado con un aviso hasta que configures el checkout real.
- `ALLOW_MANUAL_PRO_ACTIVATION` estaba referenciado en el código pero nunca
  definido en settings, así que el endpoint manual siempre devolvía 405. Ahora
  existe y es `False` por defecto.
- Un webhook con credenciales faltantes devuelve **503**, no 400: es un
  problema nuestro y el proveedor debe reintentar, no darla por rechazada.
- 50 tests (antes 43).

---

## 6. Puesta en marcha en la VPS: orden recomendado

### Fase 0 — Antes de tocar el servidor (1–2 días)

- [ ] Iniciar actividades en el SII (prerrequisito legal para cobrar).
- [ ] Crear la cuenta en Flow.cl (o Mercado Pago) y el producto/suscripción.
- [ ] Crear el producto en Gumroad/Paddle para la licencia self-hosted.
- [ ] Completar los datos de la VPS en tu nota privada.
- [ ] Decidir el dominio y apuntar el DNS.

### Fase 1 — Servidor (1 día)

```bash
# Sistema base (Debian/Ubuntu)
sudo apt update && sudo apt install -y postgresql nginx python3-venv

# Base de datos
sudo -u postgres psql <<'SQL'
CREATE USER gearstack WITH PASSWORD '<PASSWORD_Fuerte>';
CREATE DATABASE gearstack OWNER gearstack;
ALTER DATABASE gearstack SET timezone TO 'America/Santiago';
SQL

# Codigo y usuario de servicio
sudo useradd --system --create-home --home-dir /opt/gearstack gearstack
sudo -u gearstack git clone git@github.com:KmodeException/gearstack.git /opt/gearstack
cd /opt/gearstack
sudo -u gearstack python3 -m venv .venv
sudo -u gearstack .venv/bin/pip install -r requirements.txt
```

### Fase 2 — Configuración (1 hora)

```bash
cp .env.production.example .env.production
sudo nano .env.production     # completar valores
sudo chmod 600 .env.production
sudo chown gearstack:gearstack .env.production
```

Valores que **no** puedes dejar sin configurar:

| Variable | Valor |
|---|---|
| `DJANGO_SECRET_KEY` | el que esta en tu nota privada |
| `ALLOWED_HOSTS` | tu dominio |
| `CSRF_TRUSTED_ORIGINS` | `https://tu-dominio` (con https, o los formularios dan 403) |
| `DATABASE_URL` | `postgres://gearstack:<pass>@127.0.0.1:5432/gearstack` |
| `BILLING_PROVIDER` | `flow` o `mercadopago` |
| `BILLING_WEBHOOK_SECRET` | el secreto que te da el proveedor |
| `BILLING_CHECKOUT_URL` | el link de pago real |
| `SOURCE_URL` | la URL del repo (ya viene por defecto) |

```bash
sudo -u gearstack .venv/bin/python manage.py migrate --noinput
sudo -u gearstack .venv/bin/python manage.py collectstatic --noinput
sudo -u gearstack .venv/bin/python manage.py createsuperuser
```

### Fase 3 — Servicio y proxy (1 hora)

```bash
sudo cp deploy/gearstack.service /etc/systemd/system/
sudo systemctl daemon-reload
sudo systemctl enable --now gearstack
sudo systemctl status gearstack

sudo cp deploy/nginx-site.conf /etc/nginx/sites-available/gearstack
# editar server_name y las rutas del certificado
sudo ln -s /etc/nginx/sites-available/gearstack /etc/nginx/sites-enabled/
sudo nginx -t && sudo systemctl reload nginx
sudo certbot --nginx -d tu-dominio.cl -d www.tu-dominio.cl
```

### Fase 4 — Verificación (30 min)

```bash
cd /opt/gearstack
./scripts/verify_deploy.sh
```

Comprobaciones manuales:

```bash
curl -I https://tu-dominio.cl/health/                    # 200
curl -sI https://tu-dominio.cl/static/css/app.<hash>.css # 200 + gzip
```

Prueba funcional completa: crear cuenta → agregar ítem → búsqueda → CSV →
llegar al muro de 30 ítems → botón de upgrade.

### Fase 5 — Probar el pago de verdad (1 hora)

El paso que más se salta la gente y el que más cuesta cuando falla:

1. Configura en Flow/MercadoPago la URL de webhook
   `https://tu-dominio.cl/billing/webhook/`.
2. Pega el mismo secreto en el panel del proveedor y en
   `BILLING_WEBHOOK_SECRET`.
3. Compra con una tarjeta de prueba.
4. Verifica que el plan pasó a `pro` (`manage.py shell` →
   `Workspace.objects.get(...).plan`).
5. Verifica que una firma inválida devuelve **400** y una firma válida sin
   credenciales devuelve **503**.

---

## 7. Qué NO hacer

- **No vender por email en frío.** El canal del plan (grupos de técnicos,
  productoras, talleres) es el correcto; el email frío a desconocidos no
  convierte en este rubro.
- **No cobrar por instalar** (ver sección 2).
- **No hacer una app móvil.** El plan lo excluye explícitamente y es la vía
  más rápida de diluir el esfuerzo.
- **No prometer el plan Estudio** hasta que existan usuarios múltiples.
- **No tocar la AGPL.** Si alguien te pide volver a MIT, recuerda que el repo
  ya estuvo público una hora con MIT; volver atrás no recupera nada.
- **No subir la_KEY a git.** Ya aprendimos la lección con los scripts
  temporales.

---

## 8. Métricas que importan

Para un proyecto de una persona, estas cuatro:

| Métrica | Por qué | Meta razonable |
|---|---|---|
| Registro → primer ítem | Si no crean un ítem, no van a pagar | > 60% |
| Ítems por cuenta activa | Mide el apego real | > 8 de mediana |
| Free → Pro | La conversión que paga las facturas | > 5% |
| Horas de soporte por cliente | **El costo real que mata el margen** | < 30 min/mes |

La cuarta es la que nadie mide y la que decide si esto es un negocio o un
proyecto. Si cada cliente te cuesta 2 horas al mes, 20 clientes son 40 horas
por 200.000 CLP: no es negocio.

---

## 9. Fuentes

- Lemon Squeezy: [Supported Countries](https://docs.lemonsqueezy.com/help/getting-started/supported-countries) ·
  [Winding down](https://www.lemonsqueezy.com/blog/saying-goodbye-to-lemon-squeezy)
- Stripe: [Managed Payments eligibility](https://docs.stripe.com/payments/managed-payments/eligibility)
- Flow: [API y firma de parametros](https://developers.flow.cl/api) · [Suscripciones](https://web.flow.cl/es-cl/suscripciones-de-pago/)
- Mercado Pago: [Webhooks y validacion de firma](https://www.mercadopago.com.co/developers/en/docs/checkout-pro/additional-content/notifications/webhooks) · [Suscripciones](https://www.mercadopago.cl/herramientas-para-vender/suscripciones)
- SII: [Ley 21.713 y requisitos de inicio de actividades](https://www.sii.cl/
contribuyentes/contribuyentes_individuales/chilenos_extranjero/iniciacion_de_actividades.htm)
- Comisiones en Chile: [comparativa de pasarelas 2026](https://digitalizame.cl/comisiones-pasarelas-de-pago-chile/)
