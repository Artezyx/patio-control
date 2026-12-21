# Patio Control

Aplicación local para supervisar inventarios, surtido, entregas y acceso a andenes. El panel reúne las diferencias de conteo, los lotes próximos a caducar y las incidencias que requieren seguimiento.

![Panel de operaciones](panel.png)

## Inicio en Windows

1. Instala Python 3.11 o 3.12 con pip. Descarga y extrae la carpeta completa.
2. Abre **iniciar.bat**. El primer inicio instala las dependencias en un entorno local y requiere internet.
3. Mantén abierta la terminal. Si el navegador no aparece, abre http://127.0.0.1:8765.
4. Crea la primera cuenta de jefatura con contraseña de 12 caracteres o más. Deja marcada la carga inicial para explorar los seis productos, ocho lotes y cinco pedidos. Desmárcala para iniciar con el almacén vacío.
5. En **Usuarios**, crea cuentas adicionales para operación o jefatura. Para detener el servidor presiona Ctrl+C en la terminal.

En macOS o Linux, desde la carpeta del proyecto, ejecuta

```sh
python3 -m venv .venv
. .venv/bin/activate
python -m pip install -r requirements.txt
python app.py
```

## Recorrido por el turno

| Objetivo | Acción | Resultado esperado con los datos iniciales |
| --- | --- | --- |
| Conciliar existencias | En Conteos, revisa L-705 y autoriza con un motivo antes de despachar P-324. | El saldo pasa de 155 a 153. Si hubo un movimiento intermedio se exige otro conteo. |
| Evitar caducidades | En Pedidos, revisa P-323 y despacha 150 piezas. | FEFO toma primero 120 de L-702 y después 30 de L-701. La bitácora conserva ambos movimientos. |
| Medir el servicio | Confirma las 150 piezas recibidas de P-323 el día de la carga inicial. | El indicador OTIF pasa de 2/3 a 3/4. |
| Aplicar PEPS | Revisa el pedido P-324. | El lote L-705 se consume antes que L-706 por su fecha de ingreso. |
| Controlar patio | Intenta asignar otra unidad al andén 2. Luego registra la salida de MX-402. | El sistema bloquea el doble uso y permite reasignar el andén liberado. |
| Rastrear pérdidas | Registra en Inventario una merma de tres piezas de L-701 con su causa. | El inventario baja tres piezas y la pérdida acumulada aumenta 387 MXN. |
| Cerrar incidencias | En Incidencias registra la acción aplicada al retraso de P-322. | Quedan guardados el responsable, la fecha de cierre y la acción. |

![Sugerencia de surtido por lote](pedidos.png)

## Indicadores y reglas

- **ABC.** Orden descendente por consumo anual en piezas multiplicado por costo unitario. La clase depende de la participación acumulada antes de agregar cada SKU. A comienza por debajo del 80 %, B entre 80 % y menos de 95 %, C desde 95 %. La clasificación cambia al agregar productos.
- **Exactitud.** Conteos sin diferencia entre todos los conteos históricos por lote, incluidos los reconteos. Un ajuste posterior conserva el resultado original.
- **OTIF.** Pedidos entregados a tiempo y completos entre los entregados y los vencidos pendientes, sin duplicarlos. Las entregas se confirman una vez por pedido con la fecha local. Una recepción incompleta abre una incidencia. El retorno físico se gestiona por separado.
- **Rotación.** PEPS prioriza la primera entrada y FEFO la primera caducidad. No se surten lotes vencidos. La sugerencia no reserva existencias. El despacho vuelve a calcular y descuenta todo el pedido en una transacción.
- **Etiquetas.** Inventario genera un código de barras Code 128 con el identificador del lote. Comprueba su lectura en la impresora y el escáner de destino.
- **Mermas.** Se registran en centavos de MXN. Los ajustes de conteo no se suman a las mermas. Evita registrar dos veces la misma pérdida.

## Acceso y almacenamiento

Operación puede registrar entradas, conteos, pedidos, despachos, entregas, movimientos de patio e incidencias. Jefatura también administra altas de cuentas y productos, autoriza ajustes y mermas y cierra incidencias. Las cuentas comparten una base SQLite en el equipo local. Las contraseñas se almacenan mediante hash de Werkzeug. La sesión se renueva al reiniciar el servidor.

El CSV contiene todos los movimientos registrados después de la carga inicial. Para respaldar el estado completo, detén el servidor y copia **instance/patio.sqlite** en un lugar protegido. La base incluye cuentas y registros operativos. Evita publicarla. Este proyecto funciona de forma independiente de Andén WMS, sin conexión a un ERP, sincronización externa ni servicio de recuperación de contraseñas. Está configurado para uso local en un solo equipo.

## Verificación

Ejecuta `python -m unittest -v` con el entorno activo. Las pruebas crean bases temporales y cubren permisos, inventario, despacho, OTIF, etiquetas, ocupación de andenes y acciones correctivas.
