"""PDF exports for attendance reports and monthly class recaps."""
import calendar
from collections import defaultdict
from datetime import date
from html import escape
from io import BytesIO
from pathlib import Path

import reportlab
from reportlab.lib import colors
from reportlab.lib.enums import TA_CENTER
from reportlab.lib.pagesizes import A3, A4, landscape
from reportlab.lib.styles import ParagraphStyle, getSampleStyleSheet
from reportlab.lib.units import mm
from reportlab.lib.utils import ImageReader
from reportlab.pdfbase import pdfmetrics
from reportlab.pdfbase.ttfonts import TTFont
from reportlab.platypus import (
    LongTable,
    KeepTogether,
    PageBreak,
    Image as PDFImage,
    Paragraph,
    Spacer,
    SimpleDocTemplate,
    Table,
    TableStyle,
)
from pypdf import PdfReader, PdfWriter

from data.official_master import PRINCIPAL
from data.seed_official_data import ACADEMIC_YEAR
from services.attendance_export_utils import (
    CLASS_RECAP_SUBJECT_ALIASES,
    CLASS_RECAP_TITLE,
    class_recap_metadata,
    class_recap_subtitle,
    format_export_timestamp,
    format_period_time,
    month_periods,
    report_title,
)
from services.attendance_report_header import SCHOOL_REPORT_HEADER
from services.school_calendar import holiday_name, is_school_day


REPORTLAB_FONT_DIR = Path(reportlab.__file__).resolve().parent / "fonts"
pdfmetrics.registerFont(
    TTFont("AttendanceVera", str(REPORTLAB_FONT_DIR / "Vera.ttf"))
)
pdfmetrics.registerFont(
    TTFont("AttendanceVera-Bold", str(REPORTLAB_FONT_DIR / "VeraBd.ttf"))
)


STATUS_NAMES = {
    "H": "Hadir",
    "S": "Sakit",
    "I": "Izin",
    "A": "Alpa",
}
STATUS_COLORS = {
    "H": colors.HexColor("#D9EAD3"),
    "S": colors.HexColor("#CFE2F3"),
    "I": colors.HexColor("#FFF2CC"),
    "A": colors.HexColor("#F4CCCC"),
}
MONTH_NAMES = (
    "Januari",
    "Februari",
    "Maret",
    "April",
    "Mei",
    "Juni",
    "Juli",
    "Agustus",
    "September",
    "Oktober",
    "November",
    "Desember",
)
DAY_NAMES = ("Senin", "Selasa", "Rabu", "Kamis", "Jumat", "Sabtu", "Minggu")
GREEN = colors.HexColor("#0B5D3B")
GREEN_LIGHT = colors.HexColor("#E8F3ED")
GRAY = colors.HexColor("#D9D9D9")
GRID = colors.HexColor("#C7D2CC")
OFFICIAL_LOGO_DIRECTORY = (
    Path(__file__).resolve().parent.parent / "static" / "img"
)


def _paragraph(value, style):
    return Paragraph(escape(str("" if value is None else value)), style)


def _school_letterhead():
    style = ParagraphStyle(
        "AttendanceLetterhead",
        parent=getSampleStyleSheet()["Normal"],
        fontName="Times-Bold",
        fontSize=9,
        leading=11,
        alignment=TA_CENTER,
        textColor=colors.black,
    )
    return [Paragraph(escape(line), style) for line in SCHOOL_REPORT_HEADER]


def _document(output, pagesize, title):
    styles = getSampleStyleSheet()
    title_style = ParagraphStyle(
        "AttendanceTitle",
        parent=styles["Title"],
        fontName="AttendanceVera-Bold",
        fontSize=15,
        leading=19,
        textColor=GREEN,
        alignment=TA_CENTER,
        spaceAfter=4,
    )
    subtitle_style = ParagraphStyle(
        "AttendanceSubtitle",
        parent=styles["Normal"],
        fontSize=9,
        leading=12,
        textColor=colors.HexColor("#52615A"),
        alignment=TA_CENTER,
        spaceAfter=12,
    )
    small_style = ParagraphStyle(
        "AttendanceCell",
        parent=styles["Normal"],
        fontName="AttendanceVera",
        fontSize=7,
        leading=9,
    )
    header_style = ParagraphStyle(
        "AttendanceHeader",
        parent=small_style,
        fontName="AttendanceVera-Bold",
        textColor=colors.white,
        alignment=TA_CENTER,
    )

    def draw_footer(canvas, doc):
        canvas.saveState()
        canvas.setFont("AttendanceVera", 7)
        canvas.setFillColor(colors.HexColor("#52615A"))
        canvas.drawRightString(
            doc.pagesize[0] - 12 * mm, 7 * mm, f"Halaman {doc.page}"
        )
        canvas.restoreState()

    document = SimpleDocTemplate(
        output,
        pagesize=pagesize,
        leftMargin=12 * mm,
        rightMargin=12 * mm,
        topMargin=12 * mm,
        bottomMargin=14 * mm,
        title=title,
        author="SMP Negeri 5 Baleendah",
    )
    return document, title_style, subtitle_style, small_style, header_style, draw_footer


def create_attendance_report_pdf(report_date, sessions, title="Rekap Kehadiran"):
    """Create a paginated PDF for attendance sessions on one report date."""
    output = BytesIO()
    document, title_style, subtitle_style, cell_style, header_style, footer = (
        _document(output, landscape(A4), title)
    )
    rows = [[
        "Tanggal",
        "Shift",
        "Jam",
        "Kelas",
        "Mata Pelajaran",
        "NIS",
        "Nama Siswa",
        "Status",
    ]]
    for attendance_session in sessions:
        attendance_date = attendance_session["date"].date()
        for student in attendance_session.get("students", []):
            status = student.get("status", "")
            rows.append(
                [
                    attendance_date.strftime("%d-%m-%Y"),
                    attendance_session.get("shift", ""),
                    format_period_time(
                        attendance_session.get("period_label"),
                        attendance_session.get("time_label"),
                        attendance_session.get("start_time"),
                        attendance_session.get("end_time"),
                    ),
                    attendance_session.get("class_name", ""),
                    attendance_session.get("subject", ""),
                    student.get("nis", ""),
                    student.get("name", ""),
                    STATUS_NAMES.get(status, status),
                ]
            )
    table_rows = [
        [_paragraph(value, header_style) for value in rows[0]]
    ] + [
        [_paragraph(value, cell_style) for value in row]
        for row in rows[1:]
    ]
    report_table = LongTable(
        table_rows,
        repeatRows=1,
        colWidths=(58, 42, 70, 38, 105, 55, 190, 48),
        hAlign="LEFT",
    )
    report_table.setStyle(
        TableStyle(
            [
                ("BACKGROUND", (0, 0), (-1, 0), GREEN),
                ("GRID", (0, 0), (-1, -1), 0.35, GRID),
                ("VALIGN", (0, 0), (-1, -1), "MIDDLE"),
                ("LEFTPADDING", (0, 0), (-1, -1), 5),
                ("RIGHTPADDING", (0, 0), (-1, -1), 5),
                ("TOPPADDING", (0, 0), (-1, -1), 4),
                ("BOTTOMPADDING", (0, 0), (-1, -1), 4),
                ("ROWBACKGROUNDS", (0, 1), (-1, -1), [colors.white, GREEN_LIGHT]),
            ]
        )
    )
    for row_index, row in enumerate(rows[1:], start=1):
        status_code = next(
            (code for code, name in STATUS_NAMES.items() if name == row[-1]), None
        )
        if status_code:
            report_table.setStyle(
                TableStyle(
                    [("BACKGROUND", (7, row_index), (7, row_index), STATUS_COLORS[status_code])]
                )
            )
    story = [
        *_school_letterhead(),
        Spacer(1, 6),
        Paragraph(escape(title), title_style),
        Paragraph(
            escape(f"Tanggal laporan: {report_date:%d-%m-%Y}"),
            subtitle_style,
        ),
    ]
    story.append(report_table)
    document.build(story, onFirstPage=footer, onLaterPages=footer)
    output.seek(0)
    return output


def create_monthly_attendance_report_pdf(report):
    output = BytesIO()
    writer = PdfWriter()
    for class_report in report["class_reports"]:
        if (
            report["subject"]
            and not report.get("class_shift_mismatch")
            and not any(
                item["subject"] == report["subject"]
                for item in class_report["subject_summaries"]
            )
        ):
            continue
        class_output = BytesIO()
        document = SimpleDocTemplate(
            class_output,
            pagesize=landscape(A4),
            leftMargin=10 * mm,
            rightMargin=10 * mm,
            topMargin=55 * mm,
            bottomMargin=12 * mm,
            title=f"Rekap {class_report['name']} {report['month_name']} {report['year']}",
        )
        header_style = ParagraphStyle(
            "MonthlyAttendanceHeader",
            fontName="AttendanceVera-Bold",
            fontSize=7,
            leading=8,
            textColor=colors.white,
            alignment=TA_CENTER,
        )
        cell_style = ParagraphStyle(
            "MonthlyAttendanceCell",
            fontName="AttendanceVera",
            fontSize=7,
            leading=8,
            alignment=TA_CENTER,
        )
        selected_summaries = [
            summary
            for summary in class_report["subject_summaries"]
            if not report["subject"] or summary["subject"] == report["subject"]
        ]
        rows = [[
            "No",
            "Nama Siswa",
            "Kelas",
            "Mata Pelajaran",
            "H",
            "S",
            "I",
            "A",
            "Total Sesi",
            "% Kehadiran",
        ]]
        row_number = 0
        for summary in selected_summaries:
            for student in summary["students"]:
                row_number += 1
                rows.append(
                    [
                        row_number,
                        student["name"],
                        class_report["name"],
                        summary["subject"],
                        student["counts"]["H"],
                        student["counts"]["S"],
                        student["counts"]["I"],
                        student["counts"]["A"],
                        student["total"],
                        student["percentage_label"],
                    ]
                )
        table = LongTable(
            [
                [_paragraph(value, header_style) for value in rows[0]]
            ]
            + [
                [_paragraph(value, cell_style) for value in row]
                for row in rows[1:]
            ],
            repeatRows=1,
            colWidths=(28, 190, 48, 82, 35, 35, 35, 35, 56, 70),
            hAlign="LEFT",
        )
        table.setStyle(
            TableStyle(
                [
                    ("BACKGROUND", (0, 0), (-1, 0), GREEN),
                    ("GRID", (0, 0), (-1, -1), 0.4, GRID),
                    ("VALIGN", (0, 0), (-1, -1), "MIDDLE"),
                    ("ALIGN", (0, 0), (-1, -1), "CENTER"),
                    ("ALIGN", (1, 1), (1, -1), "LEFT"),
                    ("ROWBACKGROUNDS", (0, 1), (-1, -1), [colors.white, GREEN_LIGHT]),
                    ("LEFTPADDING", (0, 0), (-1, -1), 4),
                    ("RIGHTPADDING", (0, 0), (-1, -1), 4),
                    ("TOPPADDING", (0, 0), (-1, -1), 4),
                    ("BOTTOMPADDING", (0, 0), (-1, -1), 4),
                ]
            )
        )
        header_callback = lambda canvas, doc: _draw_monthly_official_header(
            canvas, doc, report, class_report
        )
        document.build(
            [table],
            onFirstPage=header_callback,
            onLaterPages=header_callback,
        )
        for page in PdfReader(class_output).pages:
            writer.add_page(page)
    writer.write(output)
    output.seek(0)
    return output


def _draw_monthly_official_header(canvas, document, report, class_report):
    page_width, page_height = landscape(A4)
    left = 13 * mm
    right = page_width - 13 * mm
    center = page_width / 2
    logo_size = 21 * mm
    logo_y = page_height - 33 * mm
    for filename, x in (
        ("logo_kabupaten_bandung.png", left),
        ("logo_smpn5_baleendah.png", right - logo_size),
    ):
        canvas.drawImage(
            ImageReader(str(OFFICIAL_LOGO_DIRECTORY / filename)),
            x,
            logo_y,
            width=logo_size,
            height=logo_size,
            preserveAspectRatio=True,
            anchor="c",
            mask="auto",
        )

    text_rows = (
        ("PEMERINTAH KABUPATEN BANDUNG", 10, True),
        ("DINAS PENDIDIKAN", 10, True),
        ("SMP NEGERI 5 BALEENDAH", 12, True),
        ("Alamat : Jl. Neglasari No. 60 Kel. Manggahang Kec. Baleendah", 7, False),
        ("email : smpnegeri5baleendah@gmail.com    NPSN : 70031473", 7, False),
    )
    y = page_height - 12 * mm
    for text, size, bold in text_rows:
        canvas.setFont(
            "AttendanceVera-Bold" if bold else "AttendanceVera",
            size,
        )
        canvas.drawCentredString(center, y, text)
        y -= 4.5 * mm

    canvas.setStrokeColor(colors.black)
    canvas.setLineWidth(1.2)
    line_y = page_height - 37 * mm
    canvas.line(left, line_y, right, line_y)
    canvas.setFillColor(colors.black)
    canvas.setFont("AttendanceVera", 8)
    canvas.drawString(
        left,
        page_height - 42 * mm,
        f"Bulan / Tahun : {report['month_name']} {report['year']}    "
        f"Shift : {class_report['shift']}",
    )
    canvas.drawString(
        left,
        page_height - 47 * mm,
        f"Kelas : {class_report['name']}    "
        f"Mata Pelajaran : {report['subject'] or 'Semua Mata Pelajaran'}",
    )


def create_attendance_session_pdf(class_name, attendance_session):
    """Create a detailed PDF for one saved attendance session."""
    session_date = attendance_session["date"].date()
    subject = attendance_session.get("subject", "Mata Pelajaran")
    title = f"Presensi {class_name} - {subject}"
    output = BytesIO()
    document, title_style, subtitle_style, cell_style, header_style, footer = (
        _document(output, landscape(A4), title)
    )
    statuses = {status: 0 for status in STATUS_NAMES}
    table_rows = [[
        _paragraph(value, header_style)
        for value in ("No.", "NIS", "Nama Siswa", "Status")
    ]]
    for row_number, student in enumerate(
        attendance_session.get("students", []), start=1
    ):
        status = student.get("status", "")
        if status in statuses:
            statuses[status] += 1
        table_rows.append(
            [
                _paragraph(row_number, cell_style),
                _paragraph(student.get("nis", ""), cell_style),
                _paragraph(student.get("name", ""), cell_style),
                _paragraph(STATUS_NAMES.get(status, status), cell_style),
            ]
        )
    report_table = LongTable(
        table_rows,
        repeatRows=1,
        colWidths=(40, 100, 440, 90),
        hAlign="LEFT",
    )
    report_table.setStyle(
        TableStyle(
            [
                ("BACKGROUND", (0, 0), (-1, 0), GREEN),
                ("GRID", (0, 0), (-1, -1), 0.35, GRID),
                ("VALIGN", (0, 0), (-1, -1), "MIDDLE"),
                ("LEFTPADDING", (0, 0), (-1, -1), 6),
                ("RIGHTPADDING", (0, 0), (-1, -1), 6),
                ("TOPPADDING", (0, 0), (-1, -1), 5),
                ("BOTTOMPADDING", (0, 0), (-1, -1), 5),
                ("ROWBACKGROUNDS", (0, 1), (-1, -1), [colors.white, GREEN_LIGHT]),
            ]
        )
    )
    for row_index, student in enumerate(
        attendance_session.get("students", []), start=1
    ):
        status = student.get("status")
        if status in STATUS_COLORS:
            report_table.setStyle(
                TableStyle(
                    [("BACKGROUND", (3, row_index), (3, row_index), STATUS_COLORS[status])]
                )
            )
    status_summary = " · ".join(
        f"{STATUS_NAMES[status]} {count}" for status, count in statuses.items()
    )
    period_label = attendance_session.get("period_label") or (
        f'Jam ke-{attendance_session.get("period", "")}'
    )
    time_label = attendance_session.get("time_label") or (
        f'{attendance_session.get("start_time", "")}-'
        f'{attendance_session.get("end_time", "")}'
    )
    story = [
        Paragraph(escape(title), title_style),
        Paragraph(
            (
                f"Kelas {class_name} - {session_date.strftime('%d-%m-%Y')} - "
                f'{attendance_session.get("shift", "")} · '
                f"{period_label} · {time_label}"
            ),
            subtitle_style,
        ),
        Paragraph(status_summary, subtitle_style),
        report_table,
    ]
    document.build(story, onFirstPage=footer, onLaterPages=footer)
    output.seek(0)
    return output


def create_class_summary_pdf(class_name, roster, sessions, title=None):
    """Create a printable monthly calendar-style class recap PDF."""
    output = BytesIO()
    report_title = title or f"Rekap Kehadiran Kelas {class_name}"
    document, title_style, subtitle_style, cell_style, header_style, footer = (
        _document(output, landscape(A3), report_title)
    )
    grouped_sessions = defaultdict(list)
    for attendance_session in sessions:
        grouped_sessions[attendance_session["date"].strftime("%Y-%m")].append(
            attendance_session
        )
    story = []
    if not grouped_sessions:
        story.extend(
            [
                Paragraph(escape(report_title), title_style),
                Paragraph("Belum ada presensi tersimpan.", subtitle_style),
            ]
        )
    for month_index, month in enumerate(sorted(grouped_sessions)):
        year, month_number = (int(value) for value in month.split("-"))
        day_count = calendar.monthrange(year, month_number)[1]
        table_rows = [[
            _paragraph(value, header_style)
            for value in (
                ["No.", "NIS", "Nama Siswa", "JK"]
                + list(range(1, day_count + 1))
                + ["H", "S", "I", "A"]
            )
        ]]
        entries = defaultdict(list)
        totals = defaultdict(lambda: {status: 0 for status in STATUS_NAMES})
        for attendance_session in grouped_sessions[month]:
            day_number = attendance_session["date"].day
            for student in attendance_session.get("students", []):
                status = student.get("status")
                if status not in STATUS_NAMES:
                    continue
                key = str(student.get("student_id") or student.get("nis"))
                entries[(key, day_number)].append(status)
                totals[key][status] += 1
        for row_number, student in enumerate(roster, start=1):
            student_key = str(student.get("_id") or student.get("nis"))
            day_values = [
                "/".join(entries[(student_key, day_number)])
                for day_number in range(1, day_count + 1)
            ]
            table_rows.append(
                [
                    _paragraph(row_number, cell_style),
                    _paragraph(student.get("nis", ""), cell_style),
                    _paragraph(student.get("name", ""), cell_style),
                    _paragraph(student.get("gender", ""), cell_style),
                    *[_paragraph(value, cell_style) for value in day_values],
                    *[
                        _paragraph(totals[student_key][status], cell_style)
                        for status in STATUS_NAMES
                    ],
                ]
            )
        widths = [22, 52, 135, 22] + [17] * day_count + [24] * 4
        recap_table = LongTable(
            table_rows,
            repeatRows=1,
            colWidths=widths,
            hAlign="LEFT",
        )
        table_commands = [
            ("BACKGROUND", (0, 0), (-1, 0), GREEN),
            ("GRID", (0, 0), (-1, -1), 0.3, GRID),
            ("VALIGN", (0, 0), (-1, -1), "MIDDLE"),
            ("ALIGN", (0, 0), (-1, -1), "CENTER"),
            ("LEFTPADDING", (0, 0), (-1, -1), 2),
            ("RIGHTPADDING", (0, 0), (-1, -1), 2),
            ("TOPPADDING", (0, 0), (-1, -1), 3),
            ("BOTTOMPADDING", (0, 0), (-1, -1), 3),
            ("ALIGN", (2, 1), (2, -1), "LEFT"),
        ]
        for day_number in range(1, day_count + 1):
            day_date = date(year, month_number, day_number)
            if day_date.weekday() >= 5 or holiday_name(day_date):
                column = 3 + day_number
                table_commands.append(
                    ("BACKGROUND", (column, 0), (column, -1), GRAY)
                )
        for status_index, status in enumerate(STATUS_NAMES):
            column = 4 + day_count + status_index
            table_commands.append(
                ("BACKGROUND", (column, 0), (column, 0), STATUS_COLORS[status])
            )
            for row_number, student in enumerate(roster, start=1):
                key = str(student.get("_id") or student.get("nis"))
                if totals[key][status]:
                    table_commands.append(
                        (
                            "BACKGROUND",
                            (column, row_number),
                            (column, row_number),
                            STATUS_COLORS[status],
                        )
                    )
        recap_table.setStyle(TableStyle(table_commands))
        holidays = [
            f"{day} {MONTH_NAMES[month_number - 1]}: {name}"
            for day in range(1, day_count + 1)
            if (name := holiday_name(date(year, month_number, day)))
        ]
        story.extend(
            [
                Paragraph(
                    escape(f"{report_title} · {MONTH_NAMES[month_number - 1]} {year}"),
                    title_style,
                ),
                Paragraph(
                    f"Tahun ajaran {ACADEMIC_YEAR} · {class_name} · Jumlah siswa {len(roster)}",
                    subtitle_style,
                ),
                recap_table,
            ]
        )
        if holidays:
            story.append(
                Paragraph("Libur: " + escape("; ".join(holidays)), cell_style)
            )
        if month_index < len(grouped_sessions) - 1:
            story.append(PageBreak())
    document.build(story, onFirstPage=footer, onLaterPages=footer)
    output.seek(0)
    return output


def _legacy_create_class_recap_pdf(report):
    output = BytesIO()
    class_name = report["school_class"]["name"]
    title = report_title(report["filters"], class_name)
    document, title_style, subtitle_style, cell_style, header_style, footer = (
        _document(output, landscape(A4), title)
    )
    small_style = ParagraphStyle(
        "AttendanceSmall",
        parent=cell_style,
        fontSize=6.5,
        leading=8,
    )
    total_counts = {
        status: sum(item["counts"][status] for item in report["subject_summaries"])
        for status in STATUS_NAMES
    }
    total_records = sum(total_counts.values())
    attendance_percentage = (
        total_counts["H"] / total_records * 100 if total_records else 0
    )
    period = (
        f'{report["filters"]["date_from"]:%d-%m-%Y} s.d. '
        f'{report["filters"]["date_to"]:%d-%m-%Y}'
    )
    generated = format_export_timestamp(report["generated_at"])
    story = [
        *_school_letterhead(),
        Spacer(1, 6),
        Paragraph(escape(title), title_style),
        Paragraph(
            escape(f"Periode: {period} · Tanggal cetak/unduh: {generated}"),
            subtitle_style,
        ),
        Paragraph(
            escape(
                "Ringkasan: "
                f'Hadir {total_counts["H"]} · Sakit {total_counts["S"]} · '
                f'Izin {total_counts["I"]} · Alpa {total_counts["A"]} · '
                f'Persentase kehadiran {attendance_percentage:.1f}%'
            ),
            subtitle_style,
        ),
        Spacer(1, 4),
    ]

    subject_rows = [[
        "Mata Pelajaran",
        "Guru",
        "Sesi Terisi",
        "Belum Diisi",
        "Belum Jatuh Tempo",
        "Hadir",
        "Sakit",
        "Izin",
        "Alpa",
        "%",
    ]]
    for item in report["subject_summaries"]:
        subject_rows.append(
            [
                item["subject"],
                item["teacher_name"],
                item["submitted"],
                item["overdue"],
                item["upcoming"],
                item["counts"]["H"],
                item["counts"]["S"],
                item["counts"]["I"],
                item["counts"]["A"],
                f'{item["percentage"]:.1f}%' if item["percentage"] is not None else "-",
            ]
        )
    story.append(
        _report_long_table(
            subject_rows,
            (100, 145, 58, 58, 78, 42, 42, 42, 42, 38),
            cell_style,
            header_style,
        )
    )

    story.append(Spacer(1, 6))
    monitoring_rows = [["Mata Pelajaran", "Guru", "Hari", "Jam", "Terisi", "Belum Diisi", "Belum Jatuh Tempo"]]
    for item in report["monitoring"]:
        monitoring_rows.append(
            [
                item["subject"],
                item["teacher_name"],
                item["weekday_name"],
                item["time_label"],
                item["submitted"],
                item["overdue"],
                item["upcoming"],
            ]
        )
    story.append(
        _report_long_table(
            monitoring_rows,
            (110, 150, 55, 160, 55, 75, 90),
            cell_style,
            header_style,
        )
    )

    for item in report["subject_summaries"]:
        if item["sessions"] == 0:
            notice = Table(
                [[
                    _paragraph(
                        f'{item["subject"]} — Belum ada presensi',
                        small_style,
                    )
                ]],
                colWidths=(720,),
            )
            notice.setStyle(
                TableStyle(
                    [
                        ("BACKGROUND", (0, 0), (-1, -1), GREEN_LIGHT),
                        ("BOX", (0, 0), (-1, -1), 0.35, GRID),
                        ("LEFTPADDING", (0, 0), (-1, -1), 5),
                        ("RIGHTPADDING", (0, 0), (-1, -1), 5),
                        ("TOPPADDING", (0, 0), (-1, -1), 4),
                        ("BOTTOMPADDING", (0, 0), (-1, -1), 4),
                    ]
                )
            )
            story.extend([notice, Spacer(1, 6)])
            continue

        student_rows = [[
            "Mata Pelajaran",
            "Guru Pengajar",
            "No.",
            "NIS",
            "Nama Siswa",
            "Hadir",
            "Sakit",
            "Izin",
            "Alpa",
            "Total",
            "%",
        ]]
        for row_number, student in enumerate(item["students"], start=1):
            status_counts = (
                student["counts"]
                if student["total"]
                else {status: "-" for status in STATUS_NAMES}
            )
            student_rows.append(
                [
                    item["subject"],
                    item["teacher_name"],
                    row_number,
                    student["nis"],
                    student["name"],
                    status_counts["H"],
                    status_counts["S"],
                    status_counts["I"],
                    status_counts["A"],
                    student["total"] if student["total"] else "-",
                    (
                        f'{student["percentage"]:.1f}%'
                        if student["percentage"] is not None
                        else "-"
                    ),
                ]
            )
        story.append(
            _report_long_table(
                student_rows,
                (90, 110, 30, 68, 160, 38, 38, 38, 38, 48, 45),
                small_style,
                header_style,
            )
        )
        story.append(Spacer(1, 6))
        session_rows = [[
            "Mata Pelajaran",
            "Guru Pengajar",
            "Tanggal",
            "Hari",
            "Jam",
            "NIS",
            "Nama Siswa",
            "Status",
        ]]
        subject_sessions = [
            session for session in report["sessions"]
            if session["subject"] == item["subject"]
            and str(session["teacher_id"]) == str(item["teacher_id"])
        ]
        for session in subject_sessions:
            session_statuses = session.get("student_statuses", {})
            for student in report["roster"]:
                student_id = str(student["_id"])
                status = session_statuses.get(student_id, "Belum diisi")
                session_rows.append(
                    [
                        item["subject"],
                        item["teacher_name"],
                        session["date_value"].strftime("%d-%m-%Y"),
                        session["weekday_name"],
                        format_period_time(
                            session.get("period_label"),
                            session.get("time_label"),
                            session.get("start_time"),
                            session.get("end_time"),
                        ),
                        student.get("nis", ""),
                        student.get("name", ""),
                        STATUS_NAMES.get(status, status),
                    ]
                )
        if len(session_rows) == 1:
            session_rows.append(
                [
                    item["subject"],
                    item["teacher_name"],
                    "-",
                    "-",
                    "-",
                    "-",
                    "-",
                    "Belum ada presensi",
                ]
            )
        story.append(
            _report_long_table(
                session_rows,
                (80, 90, 62, 35, 100, 65, 175, 54),
                small_style,
                header_style,
            )
        )

    document.build(story, onFirstPage=footer, onLaterPages=footer)
    output.seek(0)
    return output


def create_class_recap_pdf(report):
    output = BytesIO()
    class_name = report["school_class"]["name"]
    document, _title_style, subtitle_style, cell_style, header_style, footer = (
        _document(output, landscape(A3), CLASS_RECAP_TITLE)
    )
    detail_style = ParagraphStyle(
        "ClassRecapSection",
        parent=subtitle_style,
        fontName="AttendanceVera-Bold",
        fontSize=11,
        leading=14,
        textColor=GREEN,
    )

    def report_heading(section_title=None):
        letterhead_style = ParagraphStyle(
            "ClassRecapLetterhead",
            parent=cell_style,
            fontName="AttendanceVera",
            fontSize=8,
            leading=10,
            alignment=TA_CENTER,
        )
        letterhead_text = Paragraph(
            "<b>PEMERINTAH KABUPATEN BANDUNG</b><br/>"
            "<b>DINAS PENDIDIKAN</b><br/>"
            "<font size='12'><b>SMP NEGERI 5 BALEENDAH</b></font><br/>"
            "Alamat : Jl. Neglasari No. 60 Kel. Manggahang Kec. Baleendah<br/>"
            "email : smpnegeri5baleendah@gmail.com    NPSN : 70031473",
            letterhead_style,
        )
        logo_size = 22 * mm
        letterhead = Table(
            [[
                PDFImage(
                    str(OFFICIAL_LOGO_DIRECTORY / "logo_kabupaten_bandung.png"),
                    width=logo_size,
                    height=logo_size,
                    kind="proportional",
                ),
                letterhead_text,
                PDFImage(
                    str(OFFICIAL_LOGO_DIRECTORY / "logo_smpn5_baleendah.png"),
                    width=logo_size,
                    height=logo_size,
                    kind="proportional",
                ),
            ]],
            colWidths=(28 * mm, document.width - 56 * mm, 28 * mm),
        )
        letterhead.setStyle(
            TableStyle(
                [
                    ("VALIGN", (0, 0), (-1, -1), "MIDDLE"),
                    ("ALIGN", (0, 0), (-1, -1), "CENTER"),
                    ("LINEBELOW", (0, 0), (-1, -1), 1.2, colors.black),
                    ("LEFTPADDING", (0, 0), (-1, -1), 0),
                    ("RIGHTPADDING", (0, 0), (-1, -1), 0),
                    ("TOPPADDING", (0, 0), (-1, -1), 0),
                    ("BOTTOMPADDING", (0, 0), (-1, -1), 5),
                ]
            )
        )
        heading = [
            letterhead,
            Spacer(1, 5),
        ]
        if section_title:
            heading.append(Paragraph(escape(section_title), detail_style))
        return heading

    summary_rows = [[
        "Mata Pelajaran",
        "Guru Pengajar",
        "Sesi Terisi",
        "Catatan Siswa",
        "Hadir",
        "Sakit",
        "Izin",
        "Alpa",
        "Persentase Hadir",
    ]]
    for item in report["subject_summaries"]:
        summary_rows.append(
            [
                item["subject"],
                item["teacher_name"],
                item["sessions"],
                item["filled_records"],
                item["counts"]["H"],
                item["counts"]["S"],
                item["counts"]["I"],
                item["counts"]["A"],
                (
                    f'{item["percentage"]:.1f}%'
                    if item["percentage"] is not None
                    else "-"
                ),
            ]
        )
    story = report_heading()
    story.append(
        _report_long_table(
            summary_rows,
            (60 * mm, 72 * mm, 24 * mm, 28 * mm, 18 * mm, 18 * mm,
             18 * mm, 18 * mm, 35 * mm),
            cell_style,
            header_style,
        )
    )
    total_counts = {
        status: sum(
            item["counts"][status] for item in report["subject_summaries"]
        )
        for status in STATUS_NAMES
    }
    total_records = sum(total_counts.values())
    attendance_percentage = (
        total_counts["H"] / total_records * 100 if total_records else 0
    )
    story.append(
        Paragraph(
            escape(
                "Ringkasan kelas: "
                f'Hadir {total_counts["H"]} · Sakit {total_counts["S"]} · '
                f'Izin {total_counts["I"]} · Alpa {total_counts["A"]} · '
                f'Persentase kehadiran {attendance_percentage:.1f}%'
            ),
            subtitle_style,
        )
    )

    roster = report.get("roster", [])
    for item in report["subject_summaries"]:
        canonical_subject = CLASS_RECAP_SUBJECT_ALIASES.get(
            str(item["subject"]).strip().upper(), str(item["subject"]).strip().upper()
        )
        matching_sessions = [
            session
            for session in report.get("sessions", [])
            if CLASS_RECAP_SUBJECT_ALIASES.get(
                str(session["subject"]).strip().upper(),
                str(session["subject"]).strip().upper(),
            ) == canonical_subject
            and str(session.get("teacher_id")) == str(item.get("teacher_id"))
        ]
        for year, month_number, day_count in month_periods(
            report["filters"]["date_from"], report["filters"]["date_to"]
        ):
            if story:
                story.append(PageBreak())
            story.extend(
                report_heading(
                    f'Mata Pelajaran: {item["subject"]} - {item["teacher_name"]} '
                    f'| {MONTH_NAMES[month_number - 1]} {year}'
                )
            )
            header = ["No.", "NIS", "Nama Siswa", "JK"] + [
                str(day) for day in range(1, day_count + 1)
            ] + ["H", "S", "I", "A"]
            table_rows = [header]
            row_statuses = []
            sessions_by_date = defaultdict(list)
            for session in matching_sessions:
                session_date = session["date_value"]
                if session_date.year == year and session_date.month == month_number:
                    sessions_by_date[session_date.day].append(session)
            if not sessions_by_date:
                story.append(
                    Paragraph(
                        "Belum ada presensi tersimpan untuk mata pelajaran ini.",
                        cell_style,
                    )
                )
            for index, student in enumerate(roster, start=1):
                student_id = str(student["_id"])
                day_statuses = []
                totals = {status: 0 for status in STATUS_NAMES}
                for day_number in range(1, day_count + 1):
                    current_day = date(year, month_number, day_number)
                    if not is_school_day(current_day):
                        day_statuses.append("LIBUR")
                        continue
                    statuses = set()
                    for session in sessions_by_date.get(day_number, []):
                        status = session.get("student_statuses", {}).get(student_id)
                        if status in STATUS_NAMES:
                            statuses.add(status)
                    for status in statuses:
                        totals[status] += 1
                    day_statuses.append(
                        "/".join(
                            code for code in STATUS_NAMES if code in statuses
                        )
                    )
                table_rows.append(
                    [
                        str(index),
                        str(student.get("nis", "")),
                        str(student.get("name", "")),
                        str(student.get("gender", "")),
                        *day_statuses,
                        *[str(totals[status]) for status in STATUS_NAMES],
                    ]
                )
                row_statuses.append(totals)

            widths = (
                [8 * mm, 22 * mm, 50 * mm, 8 * mm]
                + [6 * mm] * day_count
                + [10 * mm] * 4
            )
            matrix = _report_long_table(
                table_rows, widths, cell_style, header_style
            )
            commands = [
                ("ALIGN", (0, 0), (-1, -1), "CENTER"),
                ("ALIGN", (2, 1), (2, -1), "LEFT"),
            ]
            for day_number in range(1, day_count + 1):
                current_day = date(year, month_number, day_number)
                if not is_school_day(current_day):
                    column = 3 + day_number
                    commands.append(
                        ("BACKGROUND", (column, 0), (column, -1), GRAY)
                    )
            for row_number, totals in enumerate(row_statuses, start=1):
                for offset, status in enumerate(STATUS_NAMES):
                    if totals[status]:
                        column = 4 + day_count + offset
                        commands.append(
                            (
                                "BACKGROUND",
                                (column, row_number),
                                (column, row_number),
                                STATUS_COLORS[status],
                            )
                        )
            matrix.setStyle(TableStyle(commands))
            story.append(matrix)

    signature = Table(
        [[
            Paragraph(
                "Mengetahui,<br/>Kepala Sekolah SMPN 5 Baleendah<br/><br/><br/>"
                f"<b>{escape(PRINCIPAL['name'])}</b><br/>"
                f"{escape(PRINCIPAL['rank'])}<br/>NIP. {escape(PRINCIPAL['nip'])}",
                cell_style,
            ),
            Paragraph(
                f"Wali Kelas {escape(class_name)}<br/><br/><br/><br/>"
                f"<b>{escape(report.get('homeroom_name') or '-')}</b>",
                cell_style,
            ),
        ]],
        colWidths=(180 * mm, 180 * mm),
        hAlign="CENTER",
    )
    signature.setStyle(
        TableStyle(
            [
                ("ALIGN", (0, 0), (-1, -1), "CENTER"),
                ("VALIGN", (0, 0), (-1, -1), "TOP"),
                ("TOPPADDING", (0, 0), (-1, -1), 8),
            ]
        )
    )
    story.extend([PageBreak(), *report_heading(), KeepTogether(signature)])
    document.build(story, onFirstPage=footer, onLaterPages=footer)
    output.seek(0)
    return output


def _report_long_table(rows, widths, cell_style, header_style):
    table_rows = [
        [_paragraph(value, header_style) for value in rows[0]]
    ] + [
        [_paragraph(value, cell_style) for value in row]
        for row in rows[1:]
    ]
    table = LongTable(table_rows, repeatRows=1, colWidths=widths, hAlign="LEFT")
    table.setStyle(
        TableStyle(
            [
                ("BACKGROUND", (0, 0), (-1, 0), GREEN),
                ("GRID", (0, 0), (-1, -1), 0.35, GRID),
                ("VALIGN", (0, 0), (-1, -1), "MIDDLE"),
                ("LEFTPADDING", (0, 0), (-1, -1), 4),
                ("RIGHTPADDING", (0, 0), (-1, -1), 4),
                ("TOPPADDING", (0, 0), (-1, -1), 3),
                ("BOTTOMPADDING", (0, 0), (-1, -1), 3),
                ("ROWBACKGROUNDS", (0, 1), (-1, -1), [colors.white, GREEN_LIGHT]),
            ]
        )
    )
    return table
