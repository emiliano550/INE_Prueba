"""Redondeo mitad hacia arriba y clases de sección (funciones puras de la API)."""

from api.main import clase, pct_1


def test_redondeo_mitad_hacia_arriba():
    assert pct_1(49, 400) == 12.3  # 12.25 -> 12.3 (round() de Python daría 12.2)
    assert pct_1(1173, 1380) == 85.0
    assert pct_1(0, 0) == 0.0


def test_clases_con_porcentaje_sin_redondear():
    assert clase(0, 10) == "gris"
    assert clase(1, 1000) == "rojo"
    assert clase(2999, 10000) == "rojo"  # 29.99 % (redondeado sería 30.0)
    assert clase(3, 10) == "amarillo"  # 30 % exacto
    assert clase(6999, 10000) == "amarillo"
    assert clase(7, 10) == "verde"  # 70 % exacto
