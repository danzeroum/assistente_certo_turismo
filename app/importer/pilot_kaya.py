"""Catálogo piloto: Kaya Ecoturismo, Bertioga/SP (D107).

Transcrito dos textos de divulgação dos passeios enviados pelo dono do produto, só para o
piloto. Nada foi inventado: preço, duração, distância, nível e o que está incluso estão como no
texto. Vagas máximas, ponto de encontro exato e fotos não constam nos textos e ficam vazios (a
ficha omite a linha e o consultor informa). A agência revisa e aprova a planilha pelo painel
antes de atender clientes reais; até lá a conta fica marcada como demonstração.

Pendência a confirmar com a agência: "Cachoeira do Elefante 3 km" e "Cachoeira do Elefante
10 km" aparecem com o mesmo valor (R$ 90,00) nos textos.
"""

from __future__ import annotations

from typing import Final

from app.domain.catalog import TourCategory, TourLevel
from app.domain.modality import Modality
from app.importer.model import PropertyData, WorkbookData

PILOT_TENANT_NAME: Final = "Kaya Ecoturismo (piloto)"
DESTINATION: Final = "Bertioga"
PARKS: Final = "Parques Estaduais"
_T, _A, _C = TourCategory.TRILHA, TourCategory.AVENTURA, TourCategory.CULTURAL

# código, título, categoria, duração, preço (R$), inclui, requisitos (percurso e cuidados),
# nível e destaques (o que se encontra no caminho). Tudo separado do mesmo texto da agência
# (D108); crianças não constam nos textos e ficam vazias. D109: os destaques das Cachoeiras do
# Elefante e da canoagem só repetem o que já está no título e no percurso (nenhum atrativo novo).
_F, _FM, _ID = TourLevel.FACIL, TourLevel.FACIL_MODERADO, TourLevel.INTERMEDIARIO_DIFICIL
_ROWS: Final[tuple[tuple[object, ...], ...]] = (
    ("KAYA01", "Poço do Limão e Cachoeira do Guaratuba", _T,
     "Das 8h30 às 15h (trilha a partir das 9h)", 90,
     f"Guia local/monitor ambiental, reserva de ingressos ({PARKS}), seguro de acidentes "
     "pessoais, kit de primeiros socorros e toalete na entrada e na saída da trilha",
     "9 km ida e volta, cerca de 90% em terreno plano", _FM,
     "Paradas para banho na Cachoeira do Guaratuba e no Poço do Limão"),
    ("KAYA02", "Trilha d'Água", _T, "4 a 5 horas", 110,
     f"Guia local, seguro de vida individual, barco e equipamentos para a travessia, ingresso "
     f"regular dos {PARKS}, fotos e registros",
     "5,4 km; acesso por travessia de rio com embarcação", _F, "Poço para banho"),
    ("KAYA03", "Aldeia Indígena do Rio Silveira", _C, "4 a 5 horas", 135,
     "Guia local, seguro de vida individual, acesso regular à aldeia, roda de conversa, "
     "degustação de pratos tradicionais (palmito assado, xipa, mandioca), exposição de "
     "artesanato, pintura corporal, cânticos guarani, fotos e registros",
     "4 km; caminhada em terreno acidentado na floresta, com travessia de pequenos riachos", _F,
     "Roda de conversa, pratos tradicionais, artesanato, pintura corporal e cânticos guarani; "
     "paradas em pontos com cachoeira"),
    ("KAYA04", "Cachoeira do Elefante (3 km ida e volta)", _T, "4 a 6 horas", 90,
     "Guia local/monitor ambiental, ingressos dos Parques Paulistas, equipamentos para "
     "travessia de rio, seguro de acidentes pessoais, fotos e vídeos de celular",
     "3 km; travessia do Rio Itapanhaú com ancoragem instalada pelos guias", _ID,
     "Cachoeira do Elefante, com travessia do Rio Itapanhaú no caminho"),
    ("KAYA05", "Canoagem no Rio Jaguareguava", _A, "3 horas", 120,
     "Colete salva-vidas, remo, embarcação, guia local e seguro de acidentes pessoais",
     "6 km; não precisa de experiência (orientação sobre técnicas de remada)", _F,
     "Remada de 6 km pelo Rio Jaguareguava, com orientação sobre técnicas de remada"),
    ("KAYA06", "Cachoeira do Elefante (10 km)", _T, "6 a 8 horas", 90,
     "Guia local/monitor ambiental, ingressos dos Parques Paulistas, equipamentos para "
     "travessia de rio, seguro de acidentes pessoais, fotos e vídeos de celular",
     "10 km descendo a Serra do Mar; terreno acidentado, travessia de rio com água na cintura "
     "(ancoragem inclusa) e morros ao longo do percurso", _ID,
     "Cachoeira do Elefante, chegando pela descida da Serra do Mar, com travessia de rio"),
    ("KAYA07", "Trilha da Torre 47", _T, "4 a 6 horas", 80,
     "Guia local/monitor ambiental, ingressos dos Parques Paulistas, seguro de acidentes "
     "pessoais, fotos e vídeos de celular",
     "8 km", _ID, "Cachoeira para banho, poços naturais e mirante"),
)  # fmt: skip


def _tour(row: tuple[object, ...]) -> PropertyData:
    code, title, category, duration, price, includes, requirements, level, highlights = row
    return PropertyData(
        code=str(code), title=str(title), neighborhood=DESTINATION, photos_url=None,
        max_guests=None, bedrooms=None, suites=None, bathrooms=None, parking_spots=None,
        has_pool=None, accepts_pets=None, allows_parties=None, ac_in_bedrooms=None,
        has_wifi=None, has_barbecue=None, beach_distance_m=None, public_notes=None,
        modalities=(Modality.PASSEIO,), meeting_point=None,
        tour_category=category,  # type: ignore[arg-type]
        duration=str(duration), price_per_person_cents=int(str(price)) * 100,
        includes=str(includes), requirements=str(requirements),
        tour_level=level,  # type: ignore[arg-type]
        highlights=str(highlights) if highlights else None,
    )  # fmt: skip


def build_pilot_catalog() -> WorkbookData:
    """Sem aba Regras preenchida: cancelamento e pagamento não constam nos textos."""
    return WorkbookData(properties=[_tour(row) for row in _ROWS])
