from django.db import models


class ScoreRiesgo(models.Model):
    score_riesgo_id = models.BigIntegerField(primary_key=True, db_column="SCORE_RIESGO_ID")
    corte_id = models.BigIntegerField(db_column="CORTE_ID")
    obligacion_id = models.BigIntegerField(db_column="OBLIGACION_ID")
    score = models.DecimalField(max_digits=5, decimal_places=2, db_column="SCORE")
    semaforo = models.CharField(max_length=10, db_column="SEMAFORO")
    fecha_calculo = models.DateTimeField(db_column="FECHA_CALCULO")

    class Meta:
        managed = False
        db_table = "NV_SCORE_RIESGO"
        unique_together = (("corte_id", "obligacion_id"),)
