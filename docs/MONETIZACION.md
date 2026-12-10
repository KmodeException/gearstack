# Modelo comercial, licencias y pagos

> Documento público. Describe qué se puede hacer con la licencia de GearStack,
> qué planes existen y cómo está integrado el cobro.
>
> La estrategia interna del proyecto (precios no publicados, economía
> unitaria, metas y canales de venta) no se publica en este repositorio.

---

## 1. Qué puedes hacer con la licencia

GearStack se distribuye bajo **AGPL-3.0-only**. En pocas palabras:

**Te permite:**

- Ejecutar GearStack, incluido comercialmente.
- Operar tu propio servicio SaaS y cobrar suscripciones.
- Modificar el código y distribuir las modificaciones.
- Instalar una copia en tu propio servidor o en el de tu empresa, gratis.
- Vender soporte, garantía, alojamiento gestionado y trabajo a medida.

**Te obliga a:**

- Publicar el código fuente de **cualquier versión modificada** que pongas a
  disposición de usuarios a través de una red (sección 13, la "network
  clause"). Si cambias el código y lo sirves como web app, debes ofrecer a tus
  usuarios el código fuente de tu versión modificada.
- Mantener intactos los avisos de copyright y la licencia.
- Licenciar el trabajo derivado bajo AGPL cuando lo distribuyas.

**Lo que un tercero no puede hacer:** levantar un clon modificado de tu SaaS
sin publicar sus cambios. Esa es justamente la garantía que ofrece la
sección 13.

El detalle está en [NOTICE](../NOTICE) y en [LICENSE](../LICENSE).

---

## 2. Lo que no se puede cobrar

La AGPL concede a cualquiera el derecho a instalar y ejecutar el código sin
modificar, sin pagar nada. Por lo tanto:

- **No se puede cobrar "por el derecho a instalar GearStack en tu servidor".**
  Ese derecho ya lo tiene todo el mundo gratis.
- **No se puede cobrar "por quitar la AGPL".** La AGPL no se puede enmendar ni
  derogar de forma unilateral.

Lo que sí se puede cobrar es el **servicio**: soporte, garantía, alojamiento
gestionado, trabajo a medida, marca propia (white-label) y reventa.

Un paquete de instalación que solo consista en el derecho a instalar no es
un producto: es algo que la licencia ya concede. La forma correcta de
empaquetarlo es agregando servicio:

    Self-Hosted + Soporte + Garantia + White-label
      - Instalación en tu propio servidor (gratis en términos de licencia,
        pero con guía de despliegue y asistencia).
      - Garantía y soporte por un período definido.
      - Permiso de marca: usar tu propia marca, sin la marca GearStack.
      - Opción de contrato de reventa para revendedores.

---

## 3. Planes

| Plan | Precio | Qué incluye |
|---|---|---|
| **Gratis** | $0 | Hospedado, 1 espacio de trabajo, hasta 30 ítems, búsqueda en vivo, export CSV |
| **Pro** | precio vigente en la web | Ítems ilimitados, export CSV, historial completo de movimientos, soporte por email |

El precio se configura con la variable `BILLING_PRO_PRICE_LABEL` y se muestra
en la landing y en la pantalla de upgrade. El límite de ítems del plan
gratuito se ajusta con `FREE_PLAN_ITEM_LIMIT`.

---

## 4. Pasarelas de pago

La app trae un webhook que funciona con varias pasarelas. Cada una autentica
las notificaciones de forma distinta, así que el endpoint las normaliza a un
formato común.

| Proveedor | Autenticación de la notificación | Estado |
|---|---|---|
| `mercadopago` | HMAC-SHA256 sobre el manifiesto `id:...;request-id:...;ts:...;` (cabecera `x-signature`) | Implementado y testeado |
| `flow` | Flow **no firma** el webhook: llega un `token` y hay que consultar el estado real en la API de Flow | Implementado |
| `stripe` | `Stripe-Signature: t=..,v1=..` | Mantenido |
| `lemonsqueezy` | HMAC-SHA256 hex del cuerpo (`X-Signature`) | Mantenido |

### Estado del checkout

La app abre el checkout **en el servidor**: llama a la pasarela, manda su
propia referencia de comercio y guarda el checkout. El webhook resuelve el
pago por esa referencia, asi que el plan se activa aunque el pagador use un
email distinto al de su cuenta.

| Proveedor | Como se abre el checkout | Recurrencia |
|---|---|---|
| `mercadopago` | `POST /checkout/preferences` (link de pago) | **Pendiente**: requiere `preapproval` + plan de suscripción |
| `flow` | `POST /payment/create` (link de pago) | **Pendiente**: requiere un plan de suscripción en el panel de Flow y registrar la tarjeta del cliente |

Mientras tanto, el plan Pro se activa por un pago y vale el ciclo del plan
(`BILLING_PRO_PERIOD_DAYS`, 30 días por defecto). El webhook ya sabe leer
los eventos de suscripción de ambos proveedores, de modo que la parte
repetitiva está lista: lo que falta es el alta del plan recurrente en el
panel de cada proveedor.

### Notas de seguridad del webhook

- **Falla cerrado**: si `BILLING_WEBHOOK_SECRET` está vacío, toda
  notificación se rechaza con **400**.
- **Anti-replay**: la marca de tiempo de la notificación tiene una ventana de
  tolerancia (`WEBHOOK_TIMESTAMP_TOLERANCE`, 5 minutos por defecto). Una
  notificación capturada y reenviada más tarde se rechaza, aunque la firma
  siga siendo válida. El control se aplica donde la marca de tiempo forma
  parte de lo firmado (Stripe `t`, Mercado Pago `ts`) y, en Lemon Squeezy,
  cuando el proveedor envía `X-Signature-Timestamp`.
- **Límite de peticiones**: `WEBHOOK_RATE_LIMIT` notificaciones por IP cada
  `WEBHOOK_RATE_WINDOW` segundos. Si se supera, responde **429**.
- **503 vs 400**: un webhook firmado correctamente pero sin credenciales del
  proveedor devuelve **503**, para que el proveedor reintente en vez de
  darla por rechazada.

### Qué pasarelas se pueden usar desde Chile

| Pasarela | Disponibilidad para un desarrollador en Chile |
|---|---|
| **Flow.cl** | Sí. Requiere cuenta, cuenta bancaria e inicio de actividades. |
| **Mercado Pago** | Sí, con cuenta de vendedor y una aplicación. |
| **Khipu** | Sí, solo transferencias. |
| **Stripe / Stripe Managed Payments** | No: Chile no es país soportado. |
| **Lemon Squeezy** | Cerró los registros el 16-11-2026 y deja de procesar pagos el 31-03-2027; solo sirve para tiendas ya abiertas. |

---

## 5. Variables de entorno

| Variable | Para qué sirve |
|---|---|
| `BILLING_PROVIDER` | `mercadopago`, `flow`, `stripe` o `lemonsqueezy`. |
| `BILLING_WEBHOOK_SECRET` | Secreto compartido con el proveedor para autenticar las notificaciones. |
| `BILLING_CHECKOUT_URL` | A dónde se manda el usuario a pagar. |
| `BILLING_MP_ACCESS_TOKEN` | Token de la API de Mercado Pago (para leer el pago). |
| `BILLING_FLOW_API_KEY` / `BILLING_FLOW_SECRET_KEY` | Credenciales de Flow (para consultar el estado del pago). |
| `BILLING_PRO_PRICE_LABEL` | Texto del precio mostrado en la web. |
| `FREE_PLAN_ITEM_LIMIT` | Ítems permitidos en el plan gratuito. |
| `ALLOW_MANUAL_PRO_ACTIVATION` | Solo para demostraciones. **`False` en producción**: activa un botón que marca el workspace como Pro sin pago. Con el flag apagado el endpoint responde **404**. |
| `BILLING_PRO_PRICE_AMOUNT` | Monto que se cobra, en la moneda de la pasarela (9990). Si el proveedor informa otro monto, el plan **no** se activa. |
| `BILLING_PRO_PERIOD_DAYS` | Días que vale el plan cuando el proveedor no informa el fin del período (30). |
| `CHECKOUT_RATE_LIMIT` / `CHECKOUT_RATE_WINDOW` | Checkouts abiertos por espacio de trabajo y ventana en segundos (5 por hora). |
| `SITE_URL` | Base del sitio para el webhook y el retorno del pago. Sin esto, esas URLs se arman con la cabecera `Host`, que manda el cliente. |

La guía completa de despliegue (variables, TLS, backups y verificación) está en
[`docs/DEPLOY.md`](DEPLOY.md).

---

## 6. Fuentes

- Flow: [API y firma de parámetros](https://developers.flow.cl/api) · [Suscripciones](https://web.flow.cl/es-cl/suscripciones-de-pago/)
- Mercado Pago: [Webhooks y validación de firma](https://www.mercadopago.com.co/developers/en/docs/checkout-pro/additional-content/notifications/webhooks) · [Suscripciones](https://www.mercadopago.cl/herramientas-para-vender/suscripciones)
- Stripe: [Managed Payments eligibility](https://docs.stripe.com/payments/managed-payments/eligibility)
- Lemon Squeezy: [Supported Countries](https://docs.lemonsqueezy.com/help/getting-started/supported-countries) · [Winding down](https://www.lemonsqueezy.com/blog/saying-goodbye-to-lemon-squeezy)
