"""Catálogo fictício de turismo: "Agência Demo Litoral & Trilhas" (D106).

Para testes, conjunto de ouro e demonstrações do Assistente Certo Turismo, sem usar dado real.
Preços e passeios inventados; cidades do litoral norte de SP e de Paraty só como referência
geográfica. Nenhum operador real é citado.
"""

from __future__ import annotations

from typing import Final

from app.domain.catalog import TourCategory, TourLevel
from app.domain.modality import Modality
from app.importer.model import PropertyData, WorkbookData

TOUR_TENANT_NAME: Final = "Agência Demo Litoral & Trilhas"
PHOTOS_BASE: Final = "https://example.com/demo-turismo/fotos"  # RFC 2606: domínio reservado
TOURS: Final = (Modality.PASSEIO,)
_C = TourCategory

# código, título, destino, ponto de encontro, categoria, duração, preço por pessoa (R$),
# vagas máximas, inclui, requisitos
_ROWS: Final[tuple[tuple[object, ...], ...]] = (
    ("ILHA01", "Escuna Volta à Ilha", "Ilhabela", "Píer da Vila, Ilhabela", _C.BARCO,
     "6 horas", 180, 40, "Paradas para banho em 3 praias, frutas e água a bordo",
     "Levar protetor solar"),
    ("ILHA02", "Trilha da Cachoeira Escondida", "Ilhabela", "Portaria do Parque Estadual, "
     "Ilhabela", _C.TRILHA, "4 horas", 90, 12, "Guia credenciado e seguro aventura",
     "A partir de 10 anos; esforço moderado; tênis fechado"),
    ("UBA01", "Mergulho de Snorkel na Ilha Anchieta", "Ubatuba", "Saco da Ribeira, Ubatuba",
     _C.AVENTURA, "5 horas", 220, 16, "Barco, máscara, snorkel e colete", "A partir de 8 anos;"
     " saber nadar"),
    ("UBA02", "Trilha das 7 Praias", "Ubatuba", "Praia da Fortaleza, Ubatuba", _C.TRILHA,
     "Dia inteiro", 120, 15, "Guia e lanche de trilha", "A partir de 14 anos; esforço alto"),
    ("PTY01", "Passeio de Lancha pelas Ilhas de Paraty", "Paraty", "Cais de Paraty", _C.BARCO,
     "5 horas", 250, 8, "Lancha privativa com marinheiro, água e gelo", "Sem restrição de idade"),
    ("PTY02", "City Tour Centro Histórico de Paraty", "Paraty", "Igreja Matriz, Paraty",
     _C.CITY_TOUR, "3 horas", 80, 20, "Guia local e degustação em alambique",
     "Calçado confortável; não indicado para carrinho de bebê"),
    ("TRF01", "Transfer Aeroporto de Guarulhos → Ubatuba", "Ubatuba", "Desembarque do "
     "Terminal 2, Aeroporto de Guarulhos", _C.TRANSFER, "4 horas", 160, 14,
     "Van com ar-condicionado e bagagem de 1 mala por pessoa", "Informar número do voo"),
    ("PAC01", "Pacote Litoral Norte 3 dias", "Ilhabela", "Recepção da agência, Ilhabela",
     _C.PACOTE, "3 dias e 2 noites", 1450, 20,
     "2 diárias em pousada com café, escuna e trilha guiada", "Quarto duplo; sujeito a "
     "lotação da pousada"),
)  # fmt: skip


# D108: nível, o que o viajante vai encontrar e orientação para crianças (fictícios).
_L = TourLevel
_EXTRAS: Final[dict[str, tuple[TourLevel, str, str]]] = {
    "ILHA01": (_L.FACIL, "Três praias de água calma com paradas para banho",
               "Indicado para famílias; crianças até 5 anos não pagam"),
    "ILHA02": (_L.MODERADO, "Cachoeira com poço para banho no meio da mata", "A partir de 10 anos"),
    "UBA01": (_L.MODERADO, "Peixes coloridos e água clara na Ilha Anchieta",
              "A partir de 8 anos, sabendo nadar"),
    "UBA02": (_L.DIFICIL, "Sete praias desertas e mirantes da costa", "A partir de 14 anos"),
    "PTY01": (_L.FACIL, "Ilhas e praias da baía de Paraty", "Livre para todas as idades"),
    "PTY02": (_L.FACIL, "Casarões coloniais, igrejas e um alambique",
              "Livre; carrinho de bebê não é indicado nas ruas de pedra"),
}  # fmt: skip


def _tour(row: tuple[object, ...]) -> PropertyData:
    (code, title, destination, meeting, category, duration, price, seats, includes,
     requirements) = row  # fmt: skip
    code = str(code)
    return PropertyData(
        code=str(code), title=str(title), neighborhood=str(destination),
        photos_url=f"{PHOTOS_BASE}/{str(code).lower()}", max_guests=int(str(seats)),
        bedrooms=None, suites=None, bathrooms=None, parking_spots=None, has_pool=None,
        accepts_pets=None, allows_parties=None, ac_in_bedrooms=None, has_wifi=None,
        has_barbecue=None, beach_distance_m=None, public_notes=None, modalities=TOURS,
        meeting_point=str(meeting),
        tour_category=category,  # type: ignore[arg-type]
        duration=str(duration), price_per_person_cents=int(str(price)) * 100,
        includes=str(includes), requirements=str(requirements),
        tour_level=_EXTRAS[code][0] if code in _EXTRAS else None,
        highlights=_EXTRAS[code][1] if code in _EXTRAS else None,
        children_info=_EXTRAS[code][2] if code in _EXTRAS else None,
    )  # fmt: skip


def build_tour_sample() -> WorkbookData:
    return WorkbookData(
        properties=[_tour(row) for row in _ROWS],
        rules={
            "cancelamento": "sem custo até 48 horas antes do passeio",
            "pagamento": "Pix ou cartão, confirmado pelo consultor",
            "clima": "com mau tempo o passeio é remarcado sem custo",
        },
    )
