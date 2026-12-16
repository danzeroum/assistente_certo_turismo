"""Aba Passeios da planilha (D106): ida e volta, validação e hash estável."""

from __future__ import annotations

import io
import re
from collections.abc import Sequence
from dataclasses import replace
from datetime import date

from openpyxl import Workbook

from app.domain.catalog import TourCategory, TourLevel
from app.domain.modality import Modality
from app.importer.analyze import analyze_workbook
from app.importer.pilot_kaya import PRODUCT_LINKS, build_pilot_catalog
from app.importer.sample import build_sample
from app.importer.schema import PASSEIOS
from app.importer.tour_sample import build_tour_sample
from app.importer.workbook import build_workbook

TODAY = date(2026, 12, 14)
HEADER = ["codigo", "titulo", "destino", "ponto_encontro", "categoria", "duracao",
          "preco_por_pessoa", "vagas_maximas", "inclui", "requisitos", "ativo"]  # fmt: skip


def _book(*rows: list[object], sheets: tuple[str, ...] = ("Passeios", "Regras")) -> bytes:
    wb = Workbook()
    wb.remove(wb.active)  # type: ignore[arg-type]
    for name in sheets:
        ws = wb.create_sheet(name)
        if name == "Passeios":
            ws.append(HEADER)
            for row in rows:
                ws.append(row)
        if name == "Regras":
            ws.append(["chave", "valor"])
    out = io.BytesIO()
    wb.save(out)
    return out.getvalue()


def test_tour_sample_roundtrip_keeps_every_field_and_hash() -> None:
    sample = build_tour_sample()
    report = analyze_workbook(build_workbook(sample), today=TODAY)
    assert report.ok, [i.describe() for i in report.errors]
    assert report.warnings == []
    assert len(report.data.properties) == 8
    assert report.data.content_hash() == sample.content_hash()
    escuna = next(p for p in report.data.properties if p.code == "ILHA01")
    assert escuna.modalities == (Modality.PASSEIO,)
    assert escuna.tour_category is TourCategory.BARCO
    assert escuna.price_per_person_cents == 18000 and escuna.max_guests == 40
    assert escuna.meeting_point == "Píer da Vila, Ilhabela"


def test_kaya_pilot_catalog_passes_validation_as_transcribed() -> None:
    """D107: o catálogo do piloto passa na mesma validação da planilha do painel (o seed não
    pode quebrar) e não inventa vagas, ponto de encontro nem fotos que a agência não informou."""
    pilot = build_pilot_catalog()
    report = analyze_workbook(build_workbook(pilot), today=TODAY)
    assert report.ok, [i.describe() for i in report.errors]
    assert report.data.content_hash() == pilot.content_hash()
    tours = report.data.properties
    assert [t.code for t in tours] == [f"KAYA0{n}" for n in range(1, 8)]
    assert [t.price_per_person_cents for t in tours] == [
        9000, 11000, 13500, 9000, 12000, 9000, 8000,
    ]  # fmt: skip
    assert all(t.max_guests is None and t.meeting_point is None for t in tours)
    # PR 6b (D126): o link oficial de cada produto no catálogo do WhatsApp Business da Kaya
    assert [t.photos_url for t in tours] == [PRODUCT_LINKS[t.code] for t in tours]
    assert all(t.photos_url and t.photos_url.startswith("https://wa.me/p/") for t in tours)
    assert all(t.neighborhood == "Bertioga" for t in tours)


def test_kaya_pilot_details_come_from_the_original_texts() -> None:
    """D110: todo passeio tem destaques e cuidados tirados das descrições originais; o que
    depende da agência (crianças, ponto de encontro, vagas, fotos) continua vazio."""
    tours = {t.code: t for t in build_pilot_catalog().properties}
    assert all(t.highlights and t.requirements and t.includes for t in tours.values())
    assert all(t.children_info is None for t in tours.values())
    assert "mini catarata" in (tours["KAYA04"].highlights or "")
    assert "rochas aquecidas pelo sol" in (tours["KAYA04"].highlights or "")
    elefante_10 = tours["KAYA06"].highlights or ""
    assert "Serra do Mar" in elefante_10 and "Casa de Pedra, monumento bissecular" in elefante_10
    canoe = tours["KAYA05"]
    assert "prainhas de água doce" in (canoe.highlights or "")
    assert "pedras de argila" in (canoe.highlights or "")
    assert "não precisa ter experiência" in (canoe.requirements or "")
    assert "ponte pênsil" in (tours["KAYA01"].highlights or "")
    assert "toalete" in (tours["KAYA01"].includes or "")
    assert "paredão de mais de 70 m" in (tours["KAYA07"].highlights or "")
    assert "pintura corporal" in (tours["KAYA03"].highlights or "")
    assert "restinga" in (tours["KAYA02"].highlights or "")


_EMOJI = re.compile("[\U0001f300-\U0001faff\u2600-\u27bf]")


def test_kaya_descriptions_keep_the_facts_and_only_fix_the_writing() -> None:
    """D125: "Sobre a experiência" de todos os passeios, sem emoji decorativo, dentro do limite
    da coluna, com os fatos do original e os erros conhecidos corrigidos."""
    tours = {t.code: t for t in build_pilot_catalog().properties}
    texts = {code: t.public_notes or "" for code, t in tours.items()}
    assert all(texts.values())
    assert all(len(t) <= PASSEIOS.column("descricao").max_length for t in texts.values())
    assert not any(_EMOJI.search(t) for t in texts.values())
    assert "aldeia indígena" in texts["KAYA03"] and "aos nossos ancestrais" in texts["KAYA03"]
    assert "monumento bissecular" in texts["KAYA06"] and "Casa de Pedra" in texts["KAYA06"]
    assert '"lugar onde a onça bebe água"' in texts["KAYA05"]
    assert "Perequê-Mirim" in texts["KAYA01"] and "70 metros" in texts["KAYA07"]
    assert texts["KAYA06"].startswith(texts["KAYA04"])
    for wrong in ("indigena ", "ao nossos", "bisecular", "parada história"):
        assert not any(wrong in t for t in texts.values()), wrong


def test_description_column_round_trips_through_the_sheet() -> None:
    report = analyze_workbook(build_workbook(build_pilot_catalog()), today=TODAY)
    imported = {t.code: t.public_notes for t in report.data.properties}
    assert imported == {t.code: t.public_notes for t in build_pilot_catalog().properties}


def test_tours_only_sheet_imports_without_property_sheets_or_warnings() -> None:
    content = _book(["UBA03", "Caiaque no Rio", "Ubatuba", None, "Aventura", "2 horas",
                     "95,50", 10, "Caiaque e colete", "Saber nadar", "Sim"])  # fmt: skip
    report = analyze_workbook(content, today=TODAY)
    assert report.ok and report.warnings == []
    (tour,) = report.data.properties
    assert tour.price_per_person_cents == 9550 and tour.tour_category is TourCategory.AVENTURA


def test_inactive_tour_is_left_out_with_warning() -> None:
    content = _book(
        ["A1", "Trilha A", "Paraty", None, "Trilha", None, 50, None, None, None, "Sim"],
        ["A2", "Trilha B", "Paraty", None, "Trilha", None, 60, None, None, None, "Não"],
    )
    report = analyze_workbook(content, today=TODAY)
    assert [p.code for p in report.data.properties] == ["A1"]
    assert [w.message for w in report.warnings] == ["A2: inativo, não será oferecido"]


def test_missing_price_and_unknown_category_point_to_row_and_column() -> None:
    content = _book(["B1", "Voo", "Paraty", None, "Helicóptero", None, None, None, None, None,
                     None])  # fmt: skip
    errors = {(e.row, e.column): e.message for e in analyze_workbook(content, today=TODAY).errors}
    assert errors[(2, "preco_por_pessoa")] == "campo obrigatório vazio"
    assert "Barco, Trilha" in errors[(2, "categoria")]


def test_code_cannot_repeat_between_tours_and_properties() -> None:
    sample = build_sample(2026)
    code = sample.properties[0].code
    tour = build_tour_sample().properties[0]
    sample.properties.append(replace(tour, code=code))
    report = analyze_workbook(build_workbook(sample), today=date(2026, 11, 21))
    assert any(e.column == "codigo" and "aba Imoveis" in e.message for e in report.errors), [
        e.describe() for e in report.errors
    ]


def test_workbook_without_any_catalog_sheet_is_an_error() -> None:
    report = analyze_workbook(_book(sheets=("Regras",)), today=TODAY)
    assert [e.message for e in report.errors] == [
        "aba 'Imoveis' não encontrada (ou a aba 'Passeios')",
        "nenhuma casa cadastrada: preencha ao menos uma linha",
    ]


def test_level_highlights_and_children_columns() -> None:
    """D108: colunas opcionais; nível fora da lista aponta linha e coluna."""
    header = [*HEADER, "nivel", "destaques", "criancas"]
    row = [
        "UBA09",
        "Caiaque",
        "Ubatuba",
        None,
        "Aventura",
        "2 horas",
        "95,00",
        10,
        None,
        "Saber nadar",
        "Sim",
        "Fácil a moderado",
        "Mangue e tartarugas",
        "A partir de 8 anos",
    ]
    report = analyze_workbook(_book_with(header, row), today=TODAY)
    assert report.ok, [i.describe() for i in report.errors]
    (tour,) = report.data.properties
    assert tour.tour_level is TourLevel.FACIL_MODERADO
    assert (tour.highlights, tour.children_info) == ("Mangue e tartarugas", "A partir de 8 anos")
    bad = analyze_workbook(_book_with(header, [*row[:11], "Radical", None, None]), today=TODAY)
    assert not bad.ok
    assert "nivel" in bad.errors[0].describe() and "Fácil a moderado" in bad.errors[0].describe()


def _book_with(header: list[str], row: Sequence[object]) -> bytes:
    wb = Workbook()
    wb.remove(wb.active)  # type: ignore[arg-type]
    sheet = wb.create_sheet("Passeios")
    sheet.append(header)
    sheet.append(row)
    wb.create_sheet("Regras").append(["chave", "valor"])
    out = io.BytesIO()
    wb.save(out)
    return out.getvalue()
