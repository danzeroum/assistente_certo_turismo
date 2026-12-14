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

from app.domain.catalog import TourCategory
from app.domain.modality import Modality
from app.importer.model import PropertyData, WorkbookData

PILOT_TENANT_NAME: Final = "Kaya Ecoturismo (piloto)"
DESTINATION: Final = "Bertioga"
PARKS: Final = "Parques Estaduais"
_T, _A, _C = TourCategory.TRILHA, TourCategory.AVENTURA, TourCategory.CULTURAL

# código, título, categoria, duração, preço (R$), inclui, requisitos (nível, percurso, trajeto)
_ROWS: Final[tuple[tuple[object, ...], ...]] = (
    ("KAYA01", "Poço do Limão e Cachoeira do Guaratuba", _T,
     "Das 8h30 às 15h (trilha a partir das 9h)", 90,
     f"Guia local/monitor ambiental, reserva de ingressos ({PARKS}), seguro de acidentes "
     "pessoais, kit de primeiros socorros e toalete na entrada e na saída da trilha",
     "Nível fácil a moderado; 9 km ida e volta, cerca de 90% em terreno plano; paradas para "
     "banho na Cachoeira do Guaratuba e no Poço do Limão"),
    ("KAYA02", "Trilha d'Água", _T, "4 a 5 horas", 110,
     f"Guia local, seguro de vida individual, barco e equipamentos para a travessia, ingresso "
     f"regular dos {PARKS}, fotos e registros",
     "Nível fácil; 5,4 km; acesso por travessia de rio com embarcação; poço para banho"),
    ("KAYA03", "Aldeia Indígena do Rio Silveira", _C, "4 a 5 horas", 135,
     "Guia local, seguro de vida individual, acesso regular à aldeia, roda de conversa, "
     "degustação de pratos tradicionais (palmito assado, xipa, mandioca), exposição de "
     "artesanato, pintura corporal, cânticos guarani, fotos e registros",
     "Nível fácil; 4 km; caminhada em terreno acidentado na floresta, travessia de pequenos "
     "riachos e paradas em pontos com cachoeira"),
    ("KAYA04", "Cachoeira do Elefante (3 km ida e volta)", _T, "4 a 6 horas", 90,
     "Guia local/monitor ambiental, ingressos dos Parques Paulistas, equipamentos para "
     "travessia de rio, seguro de acidentes pessoais, fotos e vídeos de celular",
     "Nível intermediário a difícil; 3 km; travessia do Rio Itapanhaú com ancoragem instalada "
     "pelos guias"),
    ("KAYA05", "Canoagem no Rio Jaguareguava", _A, "3 horas", 120,
     "Colete salva-vidas, remo, embarcação, guia local e seguro de acidentes pessoais",
     "Nível fácil; 6 km; não precisa de experiência (orientação sobre técnicas de remada)"),
    ("KAYA06", "Cachoeira do Elefante (10 km)", _T, "6 a 8 horas", 90,
     "Guia local/monitor ambiental, ingressos dos Parques Paulistas, equipamentos para "
     "travessia de rio, seguro de acidentes pessoais, fotos e vídeos de celular",
     "Nível intermediário a difícil; 10 km descendo a Serra do Mar; terreno acidentado, "
     "travessia de rio com água na cintura (ancoragem inclusa) e morros ao longo do percurso"),
    ("KAYA07", "Trilha da Torre 47", _T, "4 a 6 horas", 80,
     "Guia local/monitor ambiental, ingressos dos Parques Paulistas, seguro de acidentes "
     "pessoais, fotos e vídeos de celular",
     "Nível intermediário a difícil; 8 km; cachoeira para banho, poços naturais e mirante"),
)  # fmt: skip


def _tour(row: tuple[object, ...]) -> PropertyData:
    code, title, category, duration, price, includes, requirements = row
    return PropertyData(
        code=str(code), title=str(title), neighborhood=DESTINATION, photos_url=None,
        max_guests=None, bedrooms=None, suites=None, bathrooms=None, parking_spots=None,
        has_pool=None, accepts_pets=None, allows_parties=None, ac_in_bedrooms=None,
        has_wifi=None, has_barbecue=None, beach_distance_m=None, public_notes=None,
        modalities=(Modality.PASSEIO,), meeting_point=None,
        tour_category=category,  # type: ignore[arg-type]
        duration=str(duration), price_per_person_cents=int(str(price)) * 100,
        includes=str(includes), requirements=str(requirements),
    )  # fmt: skip


def build_pilot_catalog() -> WorkbookData:
    """Sem aba Regras preenchida: cancelamento e pagamento não constam nos textos."""
    return WorkbookData(properties=[_tour(row) for row in _ROWS])
