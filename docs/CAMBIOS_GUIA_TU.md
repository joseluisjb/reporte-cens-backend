# Reglas legales de la HU-E (Habeas Data)

Extracto público de la guía de cambios del reporte a TransUnion (versión 2, 04/12/2026). La guía completa es privada porque cita reuniones con CENS. Este archivo trae solo lo que usa el código: la Parte 8 (C-39 a C-44), las preguntas para jurídica y dos secciones de conceptos. Lo citan `ciclo/cumplimiento.py`, la decisión 30 de `docs/contrato/README.md` y el contrato 0.11.

Fuentes: Ley 1266 de 2008, Ley 2157 de 2021 y Manual Funcional Sector Real TransUnion v34.

Abreviaturas del texto original: **[PLAN]** Planificación de alcance global, **[FP15]** FP-15 documento ingenieril.

> Los plazos se verificaron contra el texto de la ley, pero cualquier regla de Habeas Data debe validarla el área jurídica de CENS. Mientras tanto, los plazos van en parámetros.

Prioridad: 🔴 crítico (el archivo sale rechazado, informa algo falso o expone a CENS a sanciones) · 🟠 importante · 🟡 menor.

## Estado en el backend (`dev`, 04/12/2026)

| Cambio | Regla | Estado | Dónde está |
|---|---|---|---|
| **C-39** | Aviso previo con al menos **20 días calendario** antes del corte | ✅ Hecho | Parámetro `PLAZO_AVISO_PREVIO` (20 por defecto, en `NV_PARAMETRO`). `ciclo/cumplimiento.py` clasifica cada aviso como `A_TIEMPO`, `FUERA_DE_PLAZO`, `REBOTADO` o `SIN_AVISO`. Un aviso rebotado no cuenta. Rutas `/avisos-previos/` (RF36, RF37) |
| **C-40** | Obligaciones de hasta el 15 % de un SMMLV: dos avisos en días distintos | ⏳ Sin decidir | No está en el código ni en el contrato. Hay que preguntar a jurídica (decisión 30, punto 4) |
| **C-41** | Revisión jurídica: primer reporte negativo más de **18 meses** después de la exigibilidad, o **8 años o más** en mora | ✅ Hecho (RF56 propuesto) | Alertas `PRIMER_REPORTE_TARDIO` y `DATO_CADUCADO` en `ciclo/cumplimiento.py`. El concepto del abogado se guarda en `NV_CONCEPTO_JURIDICO`. Rutas `/revision-juridica/` (pantalla 23). Ya no hay eliminación automática a los 4 años. Qué hacer con un dato caducado sigue pendiente con jurídica (OBS-E-05) |
| **C-42** | Qué significa "bloquear el reporte negativo" en un reporte total | 🟠 Solución provisional | Una obligación en mora sin aviso a tiempo, o con alerta jurídica y sin un concepto que diga `REPORTAR`, **se retiene**: no va en el archivo de ese corte (`cartera/servicios.py`, como en el mockup). C-42 advierte que TransUnion marca como No reportada (R) lo que se omite, así que la respuesta de jurídica (P-JUR-01) puede cambiar esta regla |
| **C-43** | El reclamo se marca en TransUnion y la obligación se sigue reportando | ✅ Hecho | RF23 corregido y contrato 0.9.4 (`marcacion_generada`, `desmarcacion_generada`) |
| **C-44** | Decir "información negativa", no "calificación negativa" | ✅ Hecho | Fichas RF36 y RF37 del contrato 0.11 |

El **score de riesgo** (RF40 a RF42) **no** sale de esta guía. Sale del mockup de la Iteración 3: va por deudor, usa cuatro variables con pesos 35/25/25/15 y tiene umbral 60. Los topes y los pesos están por confirmar con CENS (decisión 30, punto 5).

---

## Cambios C-39 a C-44 (Parte 8 de la guía)

### C-39 🔴 RF36: el plazo es de 20 días calendario, no 15

> **Estado 04/12/2026: hecho.** Parámetro `PLAZO_AVISO_PREVIO` = 20 días calendario (contrato 0.11, decisión 30). Lo aplica `ciclo/cumplimiento.py` del backend.

**Documento y ubicación:** [PLAN] tabla de Actores ("mínimo 15 días de antelación") y RF36; [FP15] RF36 (descripción y flujo normal).

**Texto propuesto:**
> RF36. Comunicación previa. Ninguna obligación podrá reportarse por primera vez con información negativa (en mora) sin que se haya enviado al titular la comunicación previa, y hayan transcurrido **al menos 20 días calendario** desde su envío hasta la fecha del reporte.

**Por qué (para copiar):**
> La Ley 1266 de 2008, modificada por la Ley 2157 de 2021, establece que entre la comunicación previa y el reporte negativo deben mediar 20 días calendario. Los documentos del proyecto indican 15 días, lo que permitiría reportes negativos antes del plazo legal. La Ley 2157 establece además que el incumplimiento de la comunicación previa obliga a retirar el reporte, y que si la obligación no se ha extinguido debe retirarse y cumplirse la comunicación antes de reportarla de nuevo.

---

### C-40 🔴 RF36: regla de las obligaciones menores o iguales al 15% del SMMLV

> **Estado 04/12/2026: sin decidir.** No está en el contrato ni en el código. Hay que preguntarlo a jurídica.

**Documento y ubicación:** [PLAN] y [FP15] RF36.

**Texto propuesto (agregar a RF36):**
> Si el valor de la obligación es menor o igual al 15% de un salario mínimo legal mensual vigente, el reporte negativo solo procede después de **al menos dos comunicaciones enviadas en días diferentes**, y deben mediar 20 días calendario entre la última comunicación y el reporte. El valor del SMMLV será un parámetro anual.

**Por qué (para copiar):**
> La Ley 2157 de 2021 establece que, en obligaciones inferiores o iguales al 15% de un SMMLV, el dato negativo solo se reporta después de al menos dos comunicaciones en días diferentes, con 20 días calendario entre la última comunicación y el reporte. Las financiaciones de energía de usuarios residenciales pueden caer frecuentemente en este rango, así que la regla aplica a una parte importante de la cartera.

---

### C-41 🔴 Límite de 18 meses para el primer reporte negativo y caducidad de 8 años

> **Estado 04/12/2026: hecho como alerta (RF56 propuesto).** `PRIMER_REPORTE_TARDIO` (más de 18 meses) y `DATO_CADUCADO` (8 años o más). La obligación queda retenida hasta que un concepto jurídico diga `REPORTAR`. Qué hacer con el dato caducado sigue pendiente (OBS-E-05). CENS confirmó que todavía no le reporta nada a TransUnion, como supone el texto de abajo.

**Documento y ubicación:** [PLAN] y [FP15] HU-E/HU-B (no existe). Es crítico para el **primer corte** de CENS.

**Texto propuesto (nuevo RF56):**
> RF56. Oportunidad y caducidad del dato negativo. (a) El sistema debe alertar y bloquear para revisión jurídica toda obligación cuyo primer reporte negativo ocurra más de 18 meses después de su constitución en mora (fecha de exigibilidad). (b) El sistema debe identificar las obligaciones con más de 8 años desde la fecha de exigibilidad sin pago, cuyo dato negativo ha caducado, para tratamiento según la política jurídica de CENS.

**Por qué (para copiar):**
> La Ley 2157 de 2021 adicionó a los deberes de las fuentes el de reportar la información negativa de los titulares máximo 18 meses después de la constitución en mora. También estableció que el dato negativo de obligaciones no pagadas caduca a los 8 años contados desde que entra en mora y debe eliminarse (Manual v34, pág. 58). CENS nunca ha reportado, así que en su primer corte puede tener cartera morosa con más de 18 meses o más de 8 años de antigüedad. Reportarla negativamente sin análisis jurídico expone a CENS a reclamos y sanciones. El módulo en línea incluye incluso el motivo de eliminación "Caducidad por dato negativo".

---

### C-42 🔴 Definir qué significa "bloquear el reporte negativo" dentro de un reporte TOTAL

> **Estado 04/12/2026: solución provisional.** Lo que no cumple se retiene del archivo del corte, como en el mockup. Sigue pendiente P-JUR-01, porque lo omitido sale como No reportada (R).

**Documento y ubicación:** [PLAN] RF36 y observaciones de la Iteración 3; [FP15] RF36 flujo alterno ("el sistema bloquea el reporte negativo de esa obligación hasta cumplir el plazo").

**Cambio:** convertirlo en una pregunta formal al área jurídica de CENS (ver P-JUR-01) y redactar el RF con la respuesta.

**Por qué (para copiar):**
> En un reporte total no existe una opción neutra para una obligación en mora sin comunicación previa: si se omite, TransUnion la marca como No reportada (R); si se reporta al día, es información falsa (art. 4, Ley 1266); y si se reporta en mora, incumple la comunicación previa. La regla de comunicación aplica al momento en que el dato negativo se reporta por primera vez (inicio de la mora), no cada mes. El tratamiento debe definirlo CENS con su área jurídica antes de construir el generador del archivo (HU-C), como ya advierte la Planificación.

---

### C-43 🟠 RF23: la marcación de reclamos es un proceso de TransUnion y la obligación se sigue reportando

**Documento y ubicación:** [PLAN] RF23; [FP15] RF23 ("aísla la obligación del reporte negativo"; "genera los archivos de radicación y cierre").

**Texto propuesto:**
> RF23. Reclamos de Habeas Data. El sistema debe permitir al Analista registrar los reclamos de los titulares (tipología, fecha de radicación, estado y respuesta) y generar el insumo para el proceso de "Marcación de obligaciones (Reclamos Batch)" de TransUnion. La obligación en reclamo **se sigue reportando** en el archivo total. Los archivos de radicación, cierre e inconsistencias que devuelve TransUnion se cargan en el sistema (RF54). El reclamo debe resolverse dentro de los plazos de la Ley 1266 (15 días hábiles, prorrogables 8).

**Por qué (para copiar):**
> Según el Manual Sector Real v34 (pág. 55), la marcación de reclamos es un proceso masivo de TransUnion: la fuente envía la marcación y es TransUnion quien genera "un archivo de radicación con los casos que fueron efectivos en la marcación, un archivo de cierre con los casos que fueron desmarcados, y un archivo de inconsistencias". NexoVolt no genera esos archivos. "Aislar la obligación del reporte" no es correcto: si se deja de enviar, queda como No reportada (R). La ley exige marcar el reclamo en trámite, no suprimir la obligación.

---

### C-44 🟡 RF36: "calificación negativa" es un término incorrecto en Sector Real

**Documento y ubicación:** [PLAN] RF36; [FP15] RF36.

**Cambio:** reemplazar "reportada con calificación negativa (en mora)" por "reportada con información negativa (valor de mora mayor a cero)".

**Por qué (para copiar):**
> En el Registro Tipo 2 de Sector Real, el campo "Calificación" (pos. 116) es N/A. Usar ese término puede llevar a confundirlo con la calificación de riesgo de la cartera financiera (A, B, C, D, E), que no aplica a este paquete.

---

## Preguntas para el área jurídica de CENS

- **P-JUR-01.** En un reporte total, ¿qué se hace con una obligación en mora a la que no se le ha cumplido la comunicación previa (reportarla al día, omitirla o reportarla en mora)?
- **P-JUR-02.** ¿Qué medios de comunicación previa son válidos para CENS (factura, correo, SMS) y cómo se prueba el envío?
- **P-JUR-03.** Tratamiento de cartera con más de 18 meses en mora y con más de 8 años (caducidad) en el primer reporte.
- **P-JUR-04.** ¿Existe autorización de reporte a centrales firmada por cada cliente? (TransUnion genera la alerta 502 "No existe autorización de reporte" y la Ley 1266 la exige.)

---

## Conceptos

### 11.13 Permanencia del dato negativo (cuánto tiempo se ve la mora)

- **Información positiva** (pagos a tiempo): permanece de forma indefinida.
- **Información negativa con pago:** permanece el **doble del tiempo que duró la mora, máximo 4 años**, contados desde que se paga la mora o se extingue la obligación. Por ejemplo, una mora de 3 meses que se paga se ve 6 meses desde la fecha de pago.
- **Obligaciones insolutas** (nunca se pagan): el dato negativo **caduca a los 8 años** desde que la obligación entró en mora (fecha de exigibilidad), según Ley 2157.
- **Prescripción:** el doble de la mora (moras menores a 2 años) o 4 años (moras mayores a 2 años), desde la fecha de prescripción.

Por eso la **fecha de pago** y la **fecha de exigibilidad** son datos tan delicados: de ellas depende cuánto tiempo se le ve la mora a una persona.

### 11.14 Habeas Data: lo que la ley exige antes de reportar en negativo

1. **Autorización previa** del titular para reportarlo a centrales (si no existe, TransUnion genera la alerta 502).
2. **Comunicación previa:** antes del primer reporte negativo, CENS debe avisar al cliente y esperar **20 días calendario** desde el envío.
3. **Obligaciones menores o iguales al 15% de un SMMLV:** **dos comunicaciones** en días diferentes y 20 días calendario desde la última.
4. **Oportunidad:** el dato negativo debe reportarse máximo **18 meses** después de constituida la mora.
5. Si se reporta sin comunicación previa: si la obligación ya se extinguió, se retira el reporte inmediatamente; si no se ha extinguido, se retira y se cumple la comunicación antes de volver a reportar.
6. **Actualización mínima mensual** de novedades.
7. **Reclamos:** se resuelven en 15 días hábiles (prorrogables 8) y, mientras están en trámite, se marcan; la obligación no se deja de reportar.
