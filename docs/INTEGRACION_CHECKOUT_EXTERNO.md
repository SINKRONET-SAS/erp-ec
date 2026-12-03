# Integración de cobros externos: venta, factura y cobranza en el ERP EC

Módulo: `erpec_checkout`. Plan: [PLAN_HAIKY_DIAGNOSTICO_COBROS_INTEGRACIONES_DCI26.md](PLAN_HAIKY_DIAGNOSTICO_COBROS_INTEGRACIONES_DCI26.md).

Sirve para que otra aplicación (SKNOMINA, SINKRONET Facturador u otro sistema de un cliente), que ya cobró en su propio checkout, entregue ese hecho al ERP y el ERP registre cliente, venta, factura y cobranza.

**Estado:** implementado y probado en bases temporales con datos sintéticos y SRI simulado. No está instalado en ninguna instancia viva, ninguna aplicación de origen está conectada y no hay homologación.

## 1. Qué hace y qué no hace

| Hace | No hace |
|---|---|
| Registrar una sola vez cliente, orden de venta (opcional), factura contabilizada y cobro conciliado | Cobrar: el cobro ocurre en el checkout de la otra aplicación |
| Emitir el comprobante con el motor propio, o registrar el que ya emitió el origen | Verificar el cobro con la pasarela del origen: **confía en la aplicación autenticada por su clave** |
| Detener con motivo lo que no puede registrar sin suponer datos | Ajustar importes: si el total no coincide al centavo, no registra nada |
| Informar el estado derivado de la emisión real | Declarar autorizado un comprobante en cola |
| Dejar el cobro en la cuenta de pagos pendientes del diario | Registrar el depósito bancario (se concilia con el extracto) |

No hay devoluciones, anulaciones ni notificaciones hacia el origen en esta versión: las correcciones se hacen en el ERP con sus documentos nativos y el origen consulta el estado.

## 2. Configuración (administración)

1. Instalar `erpec_checkout` (requiere autorización y respaldo en instancias en uso).
2. **ERP EC > Aplicaciones integradas > Nuevo**:
   - nombre, identificador y empresa;
   - **perfil de contrato**: `Cobros externos` (bloque `collection` obligatorio) o `Compatibilidad SKNOMINA y Facturador` (el cobro se toma de `invoice.metadata`);
   - **autoridad fiscal**: `El ERP EC emite` o `El sistema de origen ya emitió`;
   - **diario de ventas**: con autoridad ERP, el diario de un punto de emisión SRI; con autoridad externa, un diario sin documentos fiscales;
   - **producto de servicio por defecto** (facturación por cantidades pedidas si se crea orden de venta);
   - **un impuesto de venta por cada tarifa** que enviará el origen;
   - **pasarelas**: el código que enviará el origen (`payphone`, `deuna`, ...) y el diario de banco o caja de su cobranza.
3. **Generar clave nueva**. Se muestra una sola vez; el ERP solo conserva su huella. Cargarla en el gestor de secretos del origen, nunca en el repositorio.
4. Activar **Recibe cobros**. Mientras falte algo, la ficha muestra «Bloqueada» con la siguiente acción.

El plan contratado de la instancia limita cuántas aplicaciones pueden estar activas y las solicitudes por minuto.

Con varias bases en un mismo servidor, la dirección pública debe resolver una sola base (filtro de base de datos): estas rutas no usan sesión.

## 3. Interfaz HTTP 1.0

Base: `https://<erp>/erpec/integrations/v1`. Autenticación: `Authorization: Bearer <clave>`. Solo HTTPS en cualquier uso fuera del equipo local.

| Operación | Ruta | Respuesta |
|---|---|---|
| Capacidades | `GET /capabilities` | Aplicación, empresa, autoridad, pasarelas, tarifas y límites |
| Registrar | `POST /checkouts` con `Idempotency-Key` | 201 registrada, 200 ya estaba, 202 conservada y detenida |
| Consultar | `GET /checkouts/<externalReference>` | Estado actual |
| Documentos | `GET /checkouts/<externalReference>/ride` o `/xml` | Solo comprobantes autorizados emitidos por el ERP |

`X-Correlation-Id` (8 a 64 caracteres) se devuelve tal cual. Cuerpo máximo 64 KB y 200 ítems.

### Cuerpo (perfil `Cobros externos`)

Los valores son ficticios.

```json
{
  "externalReference": "PEDIDO-2026-000123",
  "customer": {
    "identificationType": "04",
    "identification": "1790000000001",
    "legalName": "Cliente de ejemplo",
    "address": "Calle de ejemplo 123",
    "email": "cliente@example.com",
    "phone": "022000000"
  },
  "invoice": {
    "issueDate": "2026-12-03",
    "currency": "USD",
    "items": [
      {"code": "PLAN-A", "description": "Servicio mensual", "quantity": 1, "unitPrice": 100, "discount": 0, "vatRate": 15}
    ],
    "payments": [{"method": "20", "amount": 115}]
  },
  "collection": {"gateway": "deuna", "transactionId": "TX-000123", "amount": 115, "currency": "USD", "status": "approved", "paidAt": "2026-12-03"}
}
```

Con autoridad externa se añade el comprobante ya emitido:

```json
"externalDocument": {"number": "001-001-000000045", "accessKey": "<49 dígitos>"}
```

Reglas:

- `externalReference`: 1 a 64 caracteres, letras, números y `. _ : -`.
- `identificationType`: `04` RUC, `05` cédula, `06` pasaporte. El cliente se busca por identificación dentro de la empresa; sus datos no se sobrescriben (solo se completan dirección, correo y teléfono vacíos).
- `discount` es un importe **por unidad**. Si no equivale a un porcentaje exacto, se aplica al precio y se anota en la descripción.
- `invoice.issueDate` y `collection.paidAt` no pueden ser futuras (hora de Ecuador). Si coinciden con el día UTC en curso y en Ecuador aún es el anterior, se usa el día de Ecuador.
- `payments`: una sola forma de pago SRI por factura; su suma debe coincidir con `collection.amount`.
- `code` de un ítem usa el producto de servicio con esa referencia interna; si no hay uno solo, el producto por defecto.
- Con autoridad ERP: comprador con RUC o cédula, IVA 0 % o 15 %, forma de pago `01` o `15` a `21` y empresa en régimen general. Lo demás queda detenido con el motivo.

### Idempotencia

- La misma `externalReference` con el mismo contenido devuelve el mismo registro (`idempotent: true`). La fecha `invoice.issueDate` no cuenta como cambio de contenido y se conserva la primera.
- Otro contenido, o una `Idempotency-Key` reutilizada, responde `409 IDEMPOTENCY_PAYLOAD_CONFLICT`. Excepción: una solicitud detenida (sin venta ni cobro) puede reenviarse corregida con la misma referencia, pasarela, transacción e importe.
- La misma transacción de pasarela con otra referencia responde `409 TRANSACTION_ALREADY_RECORDED`.
- Ante un timeout, reenviar la misma solicitud o consultarla; nunca generar otra referencia para el mismo cobro.

### Respuesta

```json
{
  "success": true,
  "data": {
    "contractVersion": "1.0", "source": "ERP_EC",
    "facturadorRequestId": "ERPEC-12", "facturaId": "345",
    "externalReference": "PEDIDO-2026-000123", "idempotencyKey": "PEDIDO-2026-000123",
    "estado": "invoice_requested", "rawStatus": "completed", "fiscalAuthority": "erp",
    "numero": "001-001-000000046", "claveAcceso": "<49 dígitos>",
    "rideUrl": null, "xmlUrl": null,
    "mensaje": "Emisión solicitada; todavía no está autorizada.",
    "idempotent": false, "statusUrl": "https://<erp>/erpec/integrations/v1/checkouts/PEDIDO-2026-000123",
    "correlationId": "<correlación>"
  }
}
```

`rawStatus` es el avance comercial (`received`, `blocked`, `completed`). `estado` es la situación informada:

| `estado` | Significado |
|---|---|
| `received` | Registrada sin emisión solicitada, o comprobante emitido por el origen (el ERP no verifica su autorización) |
| `blocked` | Requiere revisión en el ERP. Con `rawStatus: blocked` no hay venta ni cobro; con `completed`, la venta y el cobro existen y falla la emisión |
| `invoice_requested` | Emisión en curso; no autorizada |
| `invoice_authorized` | Autorizada (el mensaje indica si es de pruebas) |
| `invoice_rejected` | El SRI no autorizó el comprobante |

### Errores

`{"success": false, "code": "...", "statusCode": n, "error": "...", "correlationId": "...", "data": {"code": "...", "mensaje": "..."}}`

| Código | HTTP |
|---|---|
| `INVALID_JSON`, `IDEMPOTENCY_KEY_REQUIRED` | 400 |
| `API_KEY_INVALID` | 401 |
| `APP_DISABLED`, `PLAN_LIMIT`, `NOT_ALLOWED` | 403 |
| `NOT_FOUND`, `DOCUMENT_NOT_AVAILABLE` | 404 |
| `IDEMPOTENCY_PAYLOAD_CONFLICT`, `TRANSACTION_ALREADY_RECORDED` | 409 |
| `PAYLOAD_TOO_LARGE` | 413 |
| `PAYLOAD_INVALID` | 422 |
| `RATE_LIMITED` | 429 |
| `INTERNAL_ERROR` | 500 (no se guardó nada; reenviar la misma solicitud) |

## 4. Operación diaria

**ERP EC > Checkouts externos** (o **Contabilidad > Clientes > Checkouts externos** para facturación):

- **Requiere revisión**: leer el motivo, corregir y **Reprocesar**. No quedó venta ni cobro.
- **Registrada** sin emisión: **Emitir al SRI** (solo autoridad ERP), o desde la factura. «Emitir al SRI al registrar» lo hace automáticamente; si falla, venta, factura y cobro se conservan.
- La factura muestra su origen y, si el comprobante es externo, el ERP impide emitirlo, enviarlo al Facturador o corregirlo con un comprobante propio.

Límite del anexo transaccional: una venta con comprobante externo no tiene autorización registrada en el ERP y el ATS la lista como **faltante**; debe declararse desde el sistema que la emitió o incorporarse tras una revisión contable.

## 5. Orígenes conocidos

Estos repositorios **no se modificaron**. Conectarlos requiere cambios, pruebas y autorización en cada uno.

### SKNOMINA (`nuevo_nomina`)

Su cliente ya envía el cuerpo compatible, `Authorization`, `Idempotency-Key` y `X-Correlation-Id`, y lee `data.estado`, `numero`, `claveAcceso`, `rideUrl`, `xmlUrl` y `mensaje`. En el ERP: perfil **Compatibilidad SKNOMINA y Facturador**, autoridad ERP y una pasarela por cada valor de `tx.proveedor` en minúsculas. En SKNOMINA, solo configuración:

```
SINKRONET_FACTURADOR_BASE_URL=https://<erp>
SINKRONET_FACTURADOR_INVOICE_PATH=/erpec/integrations/v1/checkouts
SINKRONET_FACTURADOR_API_KEY=<clave de la aplicación, desde el gestor de secretos>
```

A revisar antes de activar: esas variables cambian el destino de **todas** sus facturas (una sola autoridad: no emitir además en el Facturador); `rideUrl` y `xmlUrl` exigen la misma clave, así que no sirven como enlaces directos para el usuario final; su cliente no consulta el estado después, y la autorización del SRI llega más tarde.

### SINKRONET Facturador (`sinkroniq-mobile`)

El Facturador hoy **recibe** este contrato; no tiene un cliente que lo envíe al ERP. Para registrar en el ERP lo que vende y cobra el Facturador hace falta desarrollar ese envío con una bandeja durable. Como ya emite el comprobante, la aplicación en el ERP debe usar autoridad **externa** y enviar `externalDocument`. Su integración DEUNA es una referencia aparte; el ERP no comparte sus credenciales ni su punto de venta.

El sentido contrario (el ERP pide al Facturador emitir) ya existe en `erpec_fiscal_connector`. Para un mismo comprobante son excluyentes.

### Otros sistemas de clientes

Usar el perfil `Cobros externos`, una aplicación y una clave por sistema, y una bandeja de salida en el origen: guardar la solicitud, reintentar la misma hasta obtener respuesta y consultar el estado hasta uno final.

## 6. Recuperación y reversión

- Retirar una integración: **Revocar clave y apagar**. Los registros, ventas, facturas y cobros se conservan.
- Un registro erróneo se corrige con los procedimientos contables y fiscales del ERP (nota de crédito, reverso del cobro); la bandeja no se borra.
- Con `500` o sin respuesta: reenviar la misma solicitud; si ya se registró, devuelve el mismo resultado.
