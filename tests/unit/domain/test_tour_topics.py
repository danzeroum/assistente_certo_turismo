"""Perguntas sobre os passeios respondidas pelo catálogo (D108): assunto pelo código, resposta
por template, nada além do que a agência informou."""

from __future__ import annotations

from dataclasses import replace

import pytest

from app.domain.catalog import TourLevel, TourPace, parse_tour_level
from app.domain.tour_topics import (
    TourTopic,
    answer,
    pace_in_text,
    points_back,
    topic_in_text,
    tours_named,
)
from app.importer.pilot_kaya import build_pilot_catalog
from app.importer.tour_sample import build_tour_sample

KAYA = build_pilot_catalog().properties
LITORAL = build_tour_sample().properties


@pytest.mark.parametrize(
    ("text", "topic"),
    [
        ("Oi, que tipo de passeio vocês têm?", TourTopic.TIPOS),
        ("Quais são as opções?", TourTopic.TIPOS),
        ("Qual é o passeio mais leve?", TourTopic.MAIS_LEVE),
        ("Meu pai é idoso, qual dá pra ele ir?", TourTopic.MAIS_LEVE),
        ("tem algum menos puxado?", TourTopic.MAIS_LEVE),
        ("Minha mãe tem 70 anos, qual passeio ela aguenta?", TourTopic.MAIS_LEVE),
        ("E a canoagem, precisa ter experiência?", TourTopic.CUIDADOS),
        ("Tem algum passeio com cachoeira pra tomar banho?", TourTopic.DESTAQUES),
        ("Dá pra levar criança?", TourTopic.CRIANCAS),
        ("Vou com meus filhos, qual você recomenda?", TourTopic.CRIANCAS),
        ("Quais os cuidados nesse passeio?", TourTopic.CUIDADOS),
        ("O que eu preciso levar?", TourTopic.CUIDADOS),
        ("É perigoso?", TourTopic.CUIDADOS),
        ("O que a gente vai encontrar lá?", TourTopic.DESTAQUES),
        ("Como é a aldeia?", TourTopic.DESTAQUES),
        ("E a canoagem, como é?", TourTopic.DESTAQUES),
        ("Me conta mais sobre a canoagem", TourTopic.DESTAQUES),
        ("Qual você recomenda?", TourTopic.RECOMENDACAO),
        ("Não sei qual escolher", TourTopic.RECOMENDACAO),
        ("Bom dia", None),
        ("Quero reservar a canoagem", None),
    ],
)
def test_topic_in_text(text: str, topic: TourTopic | None) -> None:
    assert topic_in_text(text) == topic


def test_tours_named_by_distinctive_title_words() -> None:
    assert [t.code for t in tours_named("como é a canoagem?", KAYA)] == ["KAYA05"]
    assert [t.code for t in tours_named("e a Torre 47?", KAYA)] == ["KAYA07"]
    assert [t.code for t in tours_named("na trilha d'água", KAYA)] == ["KAYA02"]
    # "Elefante" tem duas versões: as duas, para o viajante escolher.
    assert [t.code for t in tours_named("cachoeira do elefante", KAYA)] == ["KAYA04", "KAYA06"]
    assert tours_named("qual trilha tem cachoeira?", KAYA) == []  # palavra comum não identifica
    # D110: o número junto do vizinho do título separa as duas versões; número solto, não.
    assert [t.code for t in tours_named("o elefante de 10 km", KAYA)] == ["KAYA06"]
    assert [t.code for t in tours_named("a cachoeira do elefante de 3 km", KAYA)] == ["KAYA04"]
    both = tours_named("elefante dia 10/01", KAYA)
    assert [t.code for t in both] == ["KAYA04", "KAYA06"]
    assert tours_named("dia 10, 3 pessoas", KAYA) == []
    named = tours_named("elefante de 10 km ou a canoagem?", KAYA)
    assert [t.code for t in named] == ["KAYA05", "KAYA06"]
    assert points_back("e lá, o que tem?") and not points_back("qual o mais leve?")


def test_overview_lists_every_tour_lightest_first_without_prices() -> None:
    reply = answer(TourTopic.TIPOS, KAYA)
    assert reply.codes[:3] == ("KAYA02", "KAYA03", "KAYA05") and len(reply.codes) == 7
    assert "• *Trilha d'Água* (KAYA02): Trilha · nível fácil · 4 a 5 horas" in reply.text
    assert "R$" not in reply.text and "me diga a data e quantas pessoas" in reply.text


def test_lightest_uses_only_the_informed_level() -> None:
    reply = answer(TourTopic.MAIS_LEVE, KAYA)
    assert reply.codes == ("KAYA02", "KAYA03", "KAYA05")
    assert "os mais leves são" in reply.text and "nível fácil · 5,4 km" in reply.text
    single = answer(TourTopic.MAIS_LEVE, LITORAL[:2])
    assert "o mais leve é:" in single.text and single.codes == ("ILHA01",)
    unknown = answer(TourTopic.MAIS_LEVE, [replace(t, tour_level=None) for t in KAYA])
    assert unknown.codes == () and "prefiro não arriscar" in unknown.text


def test_children_never_invents_and_points_to_the_consultant() -> None:
    kaya = answer(TourTopic.CRIANCAS, KAYA)  # a Kaya não informou nada sobre crianças
    assert "ainda não informou a orientação para crianças" in kaya.text
    assert "anos" not in kaya.text and "os de nível mais leve são" in kaya.text
    litoral = answer(TourTopic.CRIANCAS, LITORAL)
    assert "• *Trilha das 7 Praias* (UBA02): A partir de 14 anos" in litoral.text
    assert "Nos demais, o consultor confirma" in litoral.text  # transfer e pacote sem dado
    focused = answer(TourTopic.CRIANCAS, KAYA, [KAYA[4]])
    assert "nesse passeio" in focused.text and "nível fácil" in focused.text


def test_care_highlights_and_recommendation_come_from_the_catalog() -> None:
    elefante = [t for t in KAYA if "Elefante" in t.title]
    care = answer(TourTopic.CUIDADOS, KAYA, elefante)
    assert care.codes == ("KAYA04", "KAYA06") and "água na cintura" in care.text
    assert "condições do tempo" in care.text
    seen = answer(TourTopic.DESTAQUES, KAYA)
    assert "Cachoeira para banho, poços naturais" in seen.text
    assert "quase uma mini catarata" in seen.text and "Casa de Pedra" in seen.text
    litoral = answer(TourTopic.DESTAQUES, LITORAL)  # sem destaques cadastrados: fica de fora
    assert "TRF01" not in litoral.codes and "PAC01" not in litoral.codes
    canoe = answer(TourTopic.DESTAQUES, KAYA, [KAYA[4]])
    assert "prainhas de água doce" in canoe.text and "inclui colete salva-vidas" in canoe.text
    advice = answer(TourTopic.RECOMENDACAO, KAYA)
    assert "• Para ir com calma: *Trilha d'Água* (KAYA02)" in advice.text
    assert "• Cultura e tradição: *Aldeia Indígena do Rio Silveira* (KAYA03)" in advice.text
    assert "• Na água: *Canoagem no Rio Jaguareguava* (KAYA05)" in advice.text
    assert "Depende do que vocês procuram" in advice.text and "melhor" not in advice.text


def test_answers_without_data_say_so() -> None:
    bare = [replace(t, requirements=None, highlights=None, tour_level=None) for t in KAYA[:2]]
    assert answer(TourTopic.CUIDADOS, bare).codes == ()
    assert "não descreveu" in answer(TourTopic.DESTAQUES, bare).text
    fallback = answer(TourTopic.RECOMENDACAO, [replace(t, tour_category=None) for t in bare])
    assert fallback.text.startswith("Estes são os passeios")


def test_level_parsing() -> None:
    assert parse_tour_level("Fácil a moderado") is TourLevel.FACIL_MODERADO
    assert parse_tour_level("nível Intermediário a difícil") is TourLevel.INTERMEDIARIO_DIFICIL
    assert parse_tour_level("Leve") is TourLevel.FACIL and parse_tour_level("radical") is None


@pytest.mark.parametrize(
    ("text", "pace"),
    [
        ("Qual o passeio mais leve?", TourPace.LEVE),
        ("Vou com meus filhos", TourPace.LEVE),
        ("Dá pra levar criança?", TourPace.LEVE),
        ("Queremos algo tranquilo, sem muito esforço", TourPace.LEVE),
        ("Somos 2 adultos com crianças", TourPace.LEVE),
        ("Minha mãe é idosa", TourPace.LEVE),
        ("Queremos desafio, temos preparo", TourPace.PREPARADO),
        ("Tem algo mais puxado?", TourPace.PREPARADO),
        ("Somos acostumados com trilha", TourPace.PREPARADO),
        ("Quero um passeio dia 20/12 para 4 pessoas", None),
        ("Qual o mais barato?", None),
    ],
)
def test_pace_in_text(text: str, pace: TourPace | None) -> None:
    assert pace_in_text(text) is pace
