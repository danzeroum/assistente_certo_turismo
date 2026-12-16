"""Catálogo piloto: Kaya Ecoturismo, Bertioga/SP (D107).

Transcrito dos textos de divulgação dos passeios enviados pelo dono do produto, só para o
piloto. Nada foi inventado: preço, duração, distância, nível e o que está incluso estão como no
texto. Vagas máximas, ponto de encontro exato e fotos não constam nos textos e ficam vazios (a
ficha omite a linha e o consultor informa). A agência revisa e aprova a planilha pelo painel
antes de atender clientes reais; até lá a conta fica marcada como demonstração.

Pendência a confirmar com a agência: "Cachoeira do Elefante 3 km" e "Cachoeira do Elefante
10 km" aparecem com o mesmo valor (R$ 90,00) nos textos.

D110: destaques e requisitos revistos contra as descrições originais completas; orientação para
crianças, ponto de encontro, vagas e fotos seguem vazios até a agência confirmar.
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

# código, título, categoria, duração, preço (R$), inclui, requisitos (percurso, terreno e
# cuidados), nível e destaques (o que se encontra no caminho). Tudo tirado dos textos originais
# da agência (D108, D110), sem opinião nem atrativo que não esteja escrito lá. Crianças, ponto de
# encontro ("a combinar" ou só o horário), vagas e fotos não constam e ficam vazios.
_F, _FM, _ID = TourLevel.FACIL, TourLevel.FACIL_MODERADO, TourLevel.INTERMEDIARIO_DIFICIL
_ELEFANTE: Final = (
    "Complexo de cascatas que forma quase uma mini catarata, com spray d'água ao se aproximar; "
    "dá para chegar ao pé da queda e, no lado mais calmo, lanchar e descansar nas rochas "
    "aquecidas pelo sol"
)
_ELEFANTE_INCLUI: Final = (
    "Guia local/monitor ambiental, ingressos dos Parques Paulistas, equipamentos para "
    "travessia de rio, seguro de acidentes pessoais, fotos e vídeos de celular"
)
# D125: o texto "Sobre a experiência" de cada passeio, como a agência divulga, só com revisão de
# ortografia, acentos, espaçamento e pontuação (comparação em docs/kaya-revisao-descricoes.md).
# Fatos, percursos, inclusos e valores ficam como no original; emojis decorativos saem.
_ELEFANTE_SOBRE: Final = (
    "Se você conhece a Serra do Mar paulista, certamente já ouviu falar sobre a Cachoeira do "
    "Elefante, considerada por muitos a mais bonita dos Parques Estaduais e uma das mais "
    "procuradas. O atrativo mostra toda a sua majestade e potência, com o forte som das águas "
    "espalhadas em um complexo de cascatas que formam quase uma mini catarata: ao se aproximar, "
    "você fica rapidamente molhado pelo spray d'água, e ainda é possível se encantar e sentir "
    "a sua força ao chegar ao pé da queda. Os turistas também podem desfrutar o lado mais calmo "
    "do atrativo, podendo comer um lanche, descansar e relaxar nas rochas aquecidas pelo sol. "
    "No trajeto, é necessário utilizar a ancoragem instalada pelos guias durante a atividade "
    "para atravessar o Rio Itapanhaú."
)
DESCRIPTIONS: Final = {
    "KAYA01": (
        "Uma das trilhas mais visitadas de Bertioga, o percurso conta com caminhada leve na "
        "maior parte do trajeto. Após a travessia pela ponte pênsil sobre o Ribeirão "
        "Perequê-Mirim, seguimos por uma trilha mais fechada até chegar ao Poço do Limão e à "
        "Cachoeira do Guaratuba, dois pontos incríveis para banho em meio à Mata Atlântica. "
        "Após a visita aos atrativos, voltamos pelo mesmo caminho."
    ),
    "KAYA02": (
        "Considerada uma das trilhas de maior riqueza em conteúdo pedagógico, a Trilha d'Água "
        "mostra na prática a nítida transição dos estágios da restinga e seus ecossistemas. O "
        "acesso à trilha se dá após a travessia de barco de uma margem a outra do Rio Itapanhaú "
        "ou, navegando um pouco mais, pelo Rio Guaxanduva. Após desembarcar e percorrer um "
        "pequeno trecho, chegaremos a um poço para se banhar e relaxar ouvindo o som da "
        "cachoeira."
    ),
    "KAYA03": (
        "Visitar uma aldeia indígena nos reconecta aos nossos ancestrais, e estar junto aos "
        "indígenas é certamente uma experiência peculiar. Neste passeio, seremos recebidos por "
        "um dos guias da aldeia, que irá protagonizar todo o roteiro, nos levando a rios e "
        "cachoeiras e nos apresentando mais da vida indígena e de suas culturas, como rodas de "
        "conversa que contam o passado, o presente e o futuro das aldeias brasileiras, danças "
        "nativas, degustação de pratos tradicionais como palmito assado, xipa e mandioca, "
        "exposição de artesanatos, pintura corporal e cânticos guarani, que fecham a "
        "experiência em forma de agradecimentos."
    ),
    "KAYA04": _ELEFANTE_SOBRE,
    "KAYA05": (
        "Acessando por uma das zonas rurais de Bertioga, a gente se aproxima das margens do Rio "
        'Jaguareguava, que em tupi-guarani significa "lugar onde a onça bebe água". Ao '
        "chegarmos ao nosso receptivo, os turistas são orientados sobre o trajeto e as técnicas "
        "de remada, sem precisar ter experiência. À medida que começamos a subir o rio em "
        "direção à Serra, a sua água vai ficando cada vez mais doce e cristalina, sendo possível "
        "avistar os peixes que ali habitam, fazer paradas nas prainhas de água doce e ainda "
        "conhecer as suas pedras de argila espalhadas ao longo do trajeto."
    ),
    "KAYA06": (
        f"{_ELEFANTE_SOBRE} Neste trajeto de 10 km, descemos a Serra do Mar, sentido planície, "
        "onde passaremos por diversos corpos de água e riachos. Também faremos uma parada "
        "histórica na Casa de Pedra, um monumento bissecular que ainda guarda registros "
        "importantes da época em meio à Serra do Mar."
    ),
    "KAYA07": (
        "Historicamente citada na boca dos moradores locais, a Trilha da Torre 47 hoje conta com "
        "um novo traçado, diferente do antigo, que proporciona uma experiência muito mais rica "
        "do que andar em linhões de alta tensão. O trajeto é praticamente todo coberto pela copa "
        "das árvores e conta com infraestrutura que torna a caminhada mais confortável, sem "
        "perder o senso de aventura. Seus atrativos são uma linda queda de cachoeira para se "
        "banhar, poços naturais ao longo do caminho, um mirante de onde dá para avistar a Praia "
        "da Enseada e um paredão de mais de 70 metros de altura em uma rocha só, onde desce a "
        "cachoeira e forma uma piscina natural."
    ),
}
"""Texto "Sobre a experiência" por código (coluna `descricao`, D125)."""
_ROWS: Final[tuple[tuple[object, ...], ...]] = (
    ("KAYA01", "Poço do Limão e Cachoeira do Guaratuba", _T,
     "Das 8h30 às 15h (trilha a partir das 9h)", 90,
     f"Guia local/monitor ambiental, reserva de ingressos ({PARKS}), seguro de acidentes "
     "pessoais, kit de primeiros socorros e toalete na entrada e na saída da trilha",
     "9 km ida e volta, cerca de 90% em terreno plano e caminhada leve na maior parte; depois "
     "da ponte pênsil, trecho de trilha mais fechada até os atrativos; volta pelo mesmo caminho",
     _FM,
     "Travessia da ponte pênsil sobre o Ribeirão Perequê-Mirim e paradas para banho no Poço do "
     "Limão e na Cachoeira do Guaratuba, em meio à Mata Atlântica"),
    ("KAYA02", "Trilha d'Água", _T, "4 a 5 horas", 110,
     f"Guia local, seguro de vida individual, barco e equipamentos para a travessia, ingresso "
     f"regular dos {PARKS}, fotos e registros",
     "5,4 km; acesso por travessia de rio com embarcação, de uma margem a outra do Rio "
     "Itapanhaú ou navegando pelo Rio Guaxanduva", _F,
     "Transição dos estágios da restinga e seus ecossistemas, vista na prática (trilha rica em "
     "conteúdo pedagógico); poço para banho ouvindo o som da cachoeira"),
    ("KAYA03", "Aldeia Indígena do Rio Silveira", _C, "4 a 5 horas", 135,
     "Guia local, seguro de vida individual, acesso regular à aldeia, roda de conversa, "
     "degustação de pratos tradicionais (palmito assado, xipa, mandioca), exposição de "
     "artesanato, pintura corporal, cânticos guarani, fotos e registros",
     "4 km; acesso terrestre; caminhada em terreno acidentado na floresta ombrófila densa, com "
     "travessia de pequenos riachos e paradas em pontos encachoeirados", _F,
     "Roteiro conduzido por um guia da aldeia: rios e cachoeiras, rodas de conversa sobre o "
     "passado, o presente e o futuro das aldeias, danças nativas, pratos tradicionais, "
     "artesanato, pintura corporal e cânticos guarani"),
    ("KAYA04", "Cachoeira do Elefante (3 km ida e volta)", _T, "4 a 6 horas", 90,
     _ELEFANTE_INCLUI,
     "3 km; travessia do Rio Itapanhaú com ancoragem instalada pelos guias", _ID, _ELEFANTE),
    ("KAYA05", "Canoagem no Rio Jaguareguava", _A, "3 horas", 120,
     "Colete salva-vidas, remo, embarcação, guia local e seguro de acidentes pessoais",
     "6 km; não precisa ter experiência: no receptivo, orientação sobre o trajeto e as técnicas "
     "de remada; acesso por uma zona rural de Bertioga", _F,
     "Subida do rio em direção à Serra, com água cada vez mais doce e cristalina: dá para "
     "avistar peixes, parar nas prainhas de água doce e conhecer as pedras de argila do "
     "caminho. Jaguareguava, em tupi-guarani, quer dizer \"lugar onde a onça bebe água\""),
    ("KAYA06", "Cachoeira do Elefante (10 km)", _T, "6 a 8 horas", 90,
     _ELEFANTE_INCLUI,
     "10 km descendo a Serra do Mar; acesso terrestre; terreno acidentado na floresta "
     "ombrófila densa, travessia de rio com água na cintura (ancoragem inclusa) e morros ao "
     "longo de todo o percurso", _ID,
     "Complexo de cascatas da Cachoeira do Elefante, quase uma mini catarata, com spray "
     "d'água; descida da Serra do Mar rumo à planície, passando por corpos d'água e riachos; "
     "parada histórica na Casa de Pedra, monumento bissecular"),
    ("KAYA07", "Trilha da Torre 47", _T, "4 a 6 horas", 80,
     "Guia local/monitor ambiental, ingressos dos Parques Paulistas, seguro de acidentes "
     "pessoais, fotos e vídeos de celular",
     "8 km; trajeto quase todo coberto pela copa das árvores, com infraestrutura que deixa a "
     "caminhada mais confortável", _ID,
     "Cachoeira para banho, poços naturais ao longo do caminho, mirante com vista para a "
     "Praia da Enseada e paredão de mais de 70 m em uma só rocha, onde a cachoeira forma uma "
     "piscina natural"),
)  # fmt: skip


_WA_CATALOG: Final = "https://wa.me/p/{product}/5511949673366"
PRODUCT_LINKS: Final = {
    "KAYA01": _WA_CATALOG.format(product="7659189087442201"),
    "KAYA02": _WA_CATALOG.format(product="7913132682116055"),
    "KAYA03": _WA_CATALOG.format(product="8460754943947104"),
    "KAYA04": _WA_CATALOG.format(product="8321187667947352"),
    "KAYA05": _WA_CATALOG.format(product="9060078707345267"),
    "KAYA06": _WA_CATALOG.format(product="10057703410968930"),
    "KAYA07": _WA_CATALOG.format(product="7214897155226853"),
}
"""PR 6b (D126): links oficiais de cada produto no catálogo do WhatsApp Business da Kaya (fotos
do passeio). O número no fim é o telefone comercial da agência, não dado de cliente."""


def _tour(row: tuple[object, ...]) -> PropertyData:
    code, title, category, duration, price, includes, requirements, level, highlights = row
    return PropertyData(
        code=str(code), title=str(title), neighborhood=DESTINATION,
        photos_url=PRODUCT_LINKS.get(str(code)),
        max_guests=None, bedrooms=None, suites=None, bathrooms=None, parking_spots=None,
        has_pool=None, accepts_pets=None, allows_parties=None, ac_in_bedrooms=None,
        has_wifi=None, has_barbecue=None, beach_distance_m=None,
        public_notes=DESCRIPTIONS.get(str(code)),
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
