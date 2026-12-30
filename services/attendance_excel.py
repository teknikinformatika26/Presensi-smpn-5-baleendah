import re
from collections import defaultdict
from datetime import date
from io import BytesIO
from pathlib import Path

from openpyxl import Workbook
from openpyxl.drawing.image import Image as WorkbookImage
from openpyxl.styles import Alignment, Border, Font, PatternFill, Side
from openpyxl.utils import get_column_letter

from data.official_master import PRINCIPAL
from services.attendance_export_utils import (
    CLASS_RECAP_TITLE,
    class_recap_metadata,
    class_recap_subtitle,
    format_period_time,
    month_periods,
)
from services.school_calendar import MONTH_NAMES_ID, holiday_name


STATUS_CODES = ("H", "S", "I", "A")
STATUS_NAMES = {
    "H": "Hadir",
    "S": "Sakit",
    "I": "Izin",
    "A": "Alpa",
}
STATUS_FILLS = {
    "H": "D9EAD3",
    "S": "CFE2F3",
    "I": "FFF2CC",
    "A": "F4CCCC",
}
DARK_GREEN = "0B5D3B"
LIGHT_GREEN = "EAF4EE"
WEEKEND_GRAY = "D9D9D9"
GRID = "C7D2CC"
OFFICIAL_LOGO_DIRECTORY = (
    Path(__file__).resolve().parent.parent / "static" / "img"
)


def create_class_recap_workbook(report):
    workbook = Workbook()
    school_class = report["school_class"]
    filters = report["filters"]
    title = CLASS_RECAP_TITLE
    period = class_recap_subtitle(filters)
    overview = workbook.active
    overview.title = "Ringkasan"
    _style_report_sheet(overview)
    _write_metadata(overview, title, period, class_recap_metadata(report), 10)
    overview_headers = (
        "No.",
        "Mata Pelajaran",
        "Guru Pengajar",
        "Sesi Terisi",
        "Catatan Siswa",
        "Hadir",
        "Sakit",
        "Izin",
        "Alpa",
        "Persentase Hadir",
    )
    _write_table_header(overview, 5, overview_headers)
    for row_number, item in enumerate(report["subject_summaries"], start=6):
        values = (
            row_number - 5,
            item["subject"],
            item["teacher_name"],
            item["sessions"],
            item["filled_records"],
            item["counts"]["H"],
            item["counts"]["S"],
            item["counts"]["I"],
            item["counts"]["A"],
            item["percentage"] / 100 if item["percentage"] is not None else "-",
        )
        _write_table_row(overview, row_number, values)
        overview.cell(row_number, 10).number_format = "0.0%"
    overview.freeze_panes = "A6"
    overview.auto_filter.ref = (
        f"A5:J{max(5, len(report['subject_summaries']) + 5)}"
    )
    _set_column_widths(
        overview,
        (7, 24, 30, 14, 16, 11, 11, 11, 11, 18),
    )
    _autofit_columns(
        overview, 5, len(report["subject_summaries"]) + 5, max_width=40
    )
    _append_signature(
        overview,
        len(report["subject_summaries"]) + 8,
        report,
    )

    sheet_titles = {"ringkasan", "riwayat"}
    periods = list(month_periods(filters["date_from"], filters["date_to"]))
    max_matrix_column = 4 + max((days for _, _, days in periods), default=31) + 4
    for item in report["subject_summaries"]:
        sheet_title = _subject_sheet_title(item, sheet_titles)
        sheet_titles.add(sheet_title.casefold())
        sheet = workbook.create_sheet(sheet_title)
        _style_report_sheet(sheet)
        _write_metadata(
            sheet, title, period, class_recap_metadata(report), max_matrix_column
        )
        next_row = 4
        sessions = item["sessions_list"]
        for year, month_number, day_count in periods:
            month_sessions = [
                session
                for session in sessions
                if session["date_value"].year == year
                and session["date_value"].month == month_number
            ]
            next_row = _write_month_matrix(
                sheet,
                next_row,
                year,
                month_number,
                day_count,
                report["roster"],
                month_sessions,
            )
            next_row += 2
        sheet.freeze_panes = "E6"
        _append_signature(sheet, next_row, report)
        _set_month_matrix_print_layout(sheet, max_matrix_column, next_row + 8)

    history = workbook.create_sheet("Riwayat")
    _style_report_sheet(history)
    _write_metadata(
        history, title, period, class_recap_metadata(report), 10
    )
    history_headers = (
        "Tanggal",
        "Hari",
        "Kelas",
        "Mata Pelajaran",
        "Guru",
        "Shift",
        "Jam",
        "NIS",
        "Nama Siswa",
        "Status",
    )
    _write_table_header(history, 5, history_headers)
    roster_by_id = {str(student["_id"]): student for student in report["roster"]}
    row_number = 6
    for session in report["sessions"]:
        for student_id, status in session.get("student_statuses", {}).items():
            student = roster_by_id.get(student_id)
            if student is None:
                continue
            values = (
                session["date_value"],
                session["weekday_name"],
                school_class["name"],
                session["subject"],
                session["teacher_name"],
                session["shift"],
                format_period_time(
                    session.get("period_label"),
                    session.get("time_label"),
                    session.get("start_time"),
                    session.get("end_time"),
                ),
                student.get("nis", ""),
                student.get("name", ""),
                STATUS_NAMES.get(status, status),
            )
            _write_table_row(history, row_number, values)
            history.cell(row_number, 1).number_format = "dd-mm-yyyy"
            if status in STATUS_FILLS:
                history.cell(row_number, 10).fill = PatternFill(
                    "solid", fgColor=STATUS_FILLS[status]
                )
            row_number += 1
    history.freeze_panes = "A6"
    history.auto_filter.ref = f"A5:J{max(5, row_number - 1)}"
    _set_column_widths(history, (14, 12, 10, 24, 30, 10, 34, 18, 32, 18))
    _autofit_columns(history, 5, row_number - 1, max_width=44)
    _append_signature(history, row_number + 2, report)
    _set_month_matrix_print_layout(history, 10, row_number + 6)

    workbook.calculation.fullCalcOnLoad = True
    workbook.calculation.forceFullCalc = True
    workbook.calculation.calcMode = "auto"
    output = BytesIO()
    workbook.save(output)
    output.seek(0)
    return output


def create_monthly_attendance_workbook(report):
    workbook = Workbook()
    created_sheets = 0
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
        sheet = (
            workbook.active
            if created_sheets == 0
            else workbook.create_sheet()
        )
        created_sheets += 1
        sheet.title = class_report["name"][:31]
        _style_report_sheet(sheet)
        _set_column_widths(
            sheet, (8, 32, 12, 24, 13, 13, 12, 12, 14, 17)
        )
        _write_official_monthly_letterhead(sheet)
        _write_monthly_filter_metadata(sheet, report, class_report)

        selected_summary = next(
            (
                item
                for item in class_report["subject_summaries"]
                if item["subject"] == report["subject"]
            ),
            None,
        )
        if report["subject"]:
            table_students = selected_summary["students"] if selected_summary else []
            table_subject = report["subject"]
        else:
            table_students = class_report["students"]
            table_subject = "Semua Mata Pelajaran"

        header_row = 12
        headers = (
            "No",
            "Nama Siswa",
            "Kelas",
            "Mata Pelajaran",
            "Hadir (H)",
            "Sakit (S)",
            "Izin (I)",
            "Alpa (A)",
            "Total Sesi",
            "% Kehadiran",
        )
        _write_monthly_table_header(sheet, header_row, headers)
        for row_number, student in enumerate(table_students, start=header_row + 1):
            _write_monthly_table_row(
                sheet,
                row_number,
                (
                    row_number - header_row,
                    student["name"],
                    class_report["name"],
                    table_subject,
                    student["counts"]["H"],
                    student["counts"]["S"],
                    student["counts"]["I"],
                    student["counts"]["A"],
                    student["total"],
                    student["percentage"] / 100
                    if student["percentage"] is not None
                    else "-",
                ),
            )
            if student["percentage"] is not None:
                sheet.cell(row_number, 10).number_format = "0.0%"
        last_data_row = max(header_row, sheet.max_row)
        sheet.auto_filter.ref = f"A{header_row}:J{last_data_row}"
        sheet.freeze_panes = f"A{header_row + 1}"
        sheet.print_title_rows = f"{header_row}:{header_row}"

        if not report["subject"]:
            summary_row = last_data_row + 3
            sheet.merge_cells(
                start_row=summary_row,
                start_column=1,
                end_row=summary_row,
                end_column=6,
            )
            summary_title = sheet.cell(
                summary_row, 1, "Rincian Presensi per Mata Pelajaran"
            )
            summary_title.font = Font(bold=True, color=DARK_GREEN, size=11)
            _write_monthly_table_header(
                sheet,
                summary_row + 1,
                ("Mata Pelajaran", "Sesi Diisi", "Hadir (H)", "Sakit (S)", "Izin (I)", "Alpa (A)"),
                start_column=1,
            )
            for row_number, summary in enumerate(
                class_report["subject_summaries"], start=summary_row + 2
            ):
                _write_monthly_table_row(
                    sheet,
                    row_number,
                    (
                        summary["subject"],
                        summary["sessions"],
                        summary["counts"]["H"],
                        summary["counts"]["S"],
                        summary["counts"]["I"],
                        summary["counts"]["A"],
                    ),
                    start_column=1,
                )
        _autofit_columns(sheet, 1, sheet.max_row, max_width=44)
        sheet.sheet_properties.pageSetUpPr.fitToPage = True
        sheet.page_setup.orientation = "landscape"
        sheet.page_setup.fitToWidth = 1
        sheet.page_setup.fitToHeight = 0
        sheet.print_area = f"A1:J{sheet.max_row}"

    if not created_sheets:
        workbook.active.title = "Rekap"

    output = BytesIO()
    workbook.save(output)
    output.seek(0)
    return output


def _write_official_monthly_letterhead(sheet):
    centered = Alignment(horizontal="center", vertical="center", wrap_text=True)
    sheet.merge_cells("A1:B5")
    sheet.merge_cells("I1:J5")
    for row_number in range(1, 6):
        sheet.merge_cells(
            start_row=row_number,
            start_column=3,
            end_row=row_number,
            end_column=8,
        )
        sheet.row_dimensions[row_number].height = 20

    header_lines = (
        ("PEMERINTAH KABUPATEN BANDUNG", 11, True),
        ("DINAS PENDIDIKAN", 11, True),
        ("SMP NEGERI 5 BALEENDAH", 13, True),
        ("Alamat : Jl. Neglasari No. 60 Kel. Manggahang Kec. Baleendah", 8, False),
        ("email : smpnegeri5baleendah@gmail.com    NPSN : 70031473", 8, False),
    )
    for row_number, (text, size, bold) in enumerate(header_lines, start=1):
        cell = sheet.cell(row_number, 3, text)
        cell.font = Font(name="Arial", size=size, bold=bold, color="000000")
        cell.alignment = centered

    bottom = Side(style="medium", color="000000")
    for column in range(1, 11):
        sheet.cell(5, column).border = Border(bottom=bottom)

    for filename, anchor in (
        ("logo_kabupaten_bandung.png", "A1"),
        ("logo_smpn5_baleendah.png", "I1"),
    ):
        image = WorkbookImage(
            str(OFFICIAL_LOGO_DIRECTORY / filename)
        )
        scale = min(72 / image.width, 72 / image.height)
        image.width *= scale
        image.height *= scale
        sheet.add_image(image, anchor)


def _write_monthly_filter_metadata(sheet, report, class_report):
    values = (
        f"Bulan / Tahun : {report['month_name']} {report['year']}",
        f"Shift         : {class_report['shift']}",
        f"Kelas         : {class_report['name']}",
        f"Mata Pelajaran: {report['subject'] or 'Semua Mata Pelajaran'}",
    )
    for row_number, value in enumerate(values, start=7):
        sheet.merge_cells(start_row=row_number, start_column=1, end_row=row_number, end_column=10)
        cell = sheet.cell(row_number, 1, value)
        cell.font = Font(name="Arial", size=10)
        cell.alignment = Alignment(vertical="center")
        sheet.row_dimensions[row_number].height = 18


def _write_monthly_table_header(sheet, row_number, values, start_column=1):
    border = _table_border()
    for column, value in enumerate(values, start=start_column):
        cell = sheet.cell(row_number, column, value)
        cell.font = Font(bold=True, color=DARK_GREEN)
        cell.fill = PatternFill("solid", fgColor="D9EAD3")
        cell.alignment = Alignment(
            horizontal="center", vertical="center", wrap_text=True
        )
        cell.border = border
    sheet.row_dimensions[row_number].height = 30


def _write_monthly_table_row(sheet, row_number, values, start_column=1):
    border = _table_border()
    for column, value in enumerate(values, start=start_column):
        cell = sheet.cell(row_number, column, value)
        cell.border = border
        cell.alignment = Alignment(
            horizontal="center" if isinstance(value, (int, float)) else "left",
            vertical="center",
            wrap_text=True,
        )
        if row_number % 2:
            cell.fill = PatternFill("solid", fgColor=LIGHT_GREEN)


def _write_metadata(sheet, title, period, metadata, column_count):
    logo_span = 2 if column_count == 10 else 3
    right_start = column_count - logo_span + 1
    sheet.merge_cells(
        start_row=1,
        start_column=1,
        end_row=3,
        end_column=logo_span,
    )
    sheet.merge_cells(
        start_row=1,
        start_column=logo_span + 1,
        end_row=3,
        end_column=right_start - 1,
    )
    sheet.merge_cells(
        start_row=1,
        start_column=right_start,
        end_row=3,
        end_column=column_count,
    )
    header = (
        "PEMERINTAH KABUPATEN BANDUNG\n"
        "DINAS PENDIDIKAN\n"
        "SMP NEGERI 5 BALEENDAH\n"
        "Alamat : Jl. Neglasari No. 60 Kel. Manggahang Kec. Baleendah\n"
        "email : smpnegeri5baleendah@gmail.com    NPSN : 70031473"
    )
    header_cell = sheet.cell(1, logo_span + 1, header)
    header_cell.font = Font(name="Arial", size=10, bold=True, color="000000")
    header_cell.alignment = Alignment(
        horizontal="center", vertical="center", wrap_text=True
    )
    for row_number, height in ((1, 30), (2, 22), (3, 48)):
        sheet.row_dimensions[row_number].height = height

    bottom_border = Side(style="medium", color="000000")
    for column in range(1, column_count + 1):
        sheet.cell(3, column).border = Border(bottom=bottom_border)

    for filename, anchor in (
        ("logo_kabupaten_bandung.png", "A1"),
        (
            "logo_smpn5_baleendah.png",
            f"{get_column_letter(right_start)}1",
        ),
    ):
        image = WorkbookImage(str(OFFICIAL_LOGO_DIRECTORY / filename))
        scale = min(66 / image.width, 66 / image.height)
        image.width *= scale
        image.height *= scale
        sheet.add_image(image, anchor)


def _write_table_header(sheet, row_number, values):
    border = _table_border()
    for column, value in enumerate(values, start=1):
        cell = sheet.cell(row_number, column, value)
        cell.font = Font(bold=True, color="FFFFFF")
        cell.fill = PatternFill("solid", fgColor=DARK_GREEN)
        cell.alignment = Alignment(
            horizontal="center", vertical="center", wrap_text=True
        )
        cell.border = border
    sheet.row_dimensions[row_number].height = 30


def _write_table_row(sheet, row_number, values):
    border = _table_border()
    for column, value in enumerate(values, start=1):
        cell = sheet.cell(row_number, column, value)
        cell.border = border
        cell.alignment = Alignment(vertical="center", wrap_text=True)
        if isinstance(value, (int, float)):
            cell.alignment = Alignment(
                horizontal="center", vertical="center", wrap_text=True
            )
        if row_number % 2 == 0:
            cell.fill = PatternFill("solid", fgColor=LIGHT_GREEN)


def _write_month_matrix(sheet, first_header_row, year, month, day_count, roster, sessions):
    month_header_row = first_header_row
    date_header_row = first_header_row + 1
    first_student_row = first_header_row + 2
    last_student_row = first_student_row + len(roster) - 1
    date_start = 5
    date_end = date_start + day_count - 1
    status_start = date_end + 1
    last_column = status_start + len(STATUS_CODES) - 1
    border = _table_border()
    month_header = PatternFill("solid", fgColor=DARK_GREEN)
    header_font = Font(bold=True, color="FFFFFF")
    centered = Alignment(horizontal="center", vertical="center", wrap_text=True)

    for column, label in enumerate(("NO", "NIS", "NAMA SISWA", "JK"), start=1):
        sheet.merge_cells(
            start_row=month_header_row,
            start_column=column,
            end_row=date_header_row,
            end_column=column,
        )
        cell = sheet.cell(month_header_row, column, label)
        cell.fill = month_header
        cell.font = header_font
        cell.alignment = centered
        cell.border = border
    sheet.merge_cells(
        start_row=month_header_row,
        start_column=date_start,
        end_row=month_header_row,
        end_column=date_end,
    )
    sheet.cell(
        month_header_row,
        date_start,
        f"Bulan {MONTH_NAMES_ID[month - 1]} {year}",
    )
    sheet.merge_cells(
        start_row=month_header_row,
        start_column=status_start,
        end_row=month_header_row,
        end_column=last_column,
    )
    sheet.cell(month_header_row, status_start, "Keterangan")
    for column in (date_start, status_start):
        cell = sheet.cell(month_header_row, column)
        cell.fill = month_header
        cell.font = header_font
        cell.alignment = centered
        cell.border = border

    closed_dates = set()
    for day in range(1, day_count + 1):
        current_date = date(year, month, day)
        closed = current_date.weekday() >= 5 or bool(holiday_name(current_date))
        if closed:
            closed_dates.add(day)
        cell = sheet.cell(date_header_row, date_start + day - 1, day)
        cell.fill = PatternFill(
            "solid", fgColor=WEEKEND_GRAY if closed else DARK_GREEN
        )
        cell.font = Font(bold=True, color=DARK_GREEN if closed else "FFFFFF")
        cell.alignment = centered
        cell.border = border

    for offset, status in enumerate(STATUS_CODES):
        cell = sheet.cell(date_header_row, status_start + offset, status)
        cell.fill = month_header
        cell.font = header_font
        cell.alignment = centered
        cell.border = border

    day_statuses = defaultdict(lambda: defaultdict(set))
    for session in sessions:
        day = session["date_value"].day
        for student_id, status in session.get("student_statuses", {}).items():
            if status in STATUS_CODES:
                day_statuses[student_id][day].add(status)

    for offset, student in enumerate(roster):
        row_number = first_student_row + offset
        values = (
            offset + 1,
            student.get("nis", ""),
            student.get("name", ""),
            _gender_code(student.get("gender")),
        )
        _write_table_row(sheet, row_number, values)
        sheet.row_dimensions[row_number].height = 20
        sheet.cell(row_number, 3).alignment = Alignment(
            horizontal="left", vertical="center", wrap_text=True
        )

        for day in range(1, day_count + 1):
            statuses = day_statuses[str(student["_id"])].get(day, set())
            value = "/".join(status for status in STATUS_CODES if status in statuses)
            is_closed = day in closed_dates
            cell = sheet.cell(
                row_number,
                date_start + day - 1,
                "LIBUR" if is_closed else value or None,
            )
            cell.border = border
            cell.alignment = Alignment(
                horizontal="center",
                vertical="center",
                wrap_text=is_closed,
            )
            if is_closed:
                cell.fill = PatternFill("solid", fgColor=WEEKEND_GRAY)
                cell.font = Font(size=6)
            elif len(statuses) == 1:
                cell.fill = PatternFill(
                    "solid", fgColor=STATUS_FILLS[next(iter(statuses))]
                )
            elif statuses:
                cell.fill = PatternFill("solid", fgColor=LIGHT_GREEN)
            elif offset % 2:
                cell.fill = PatternFill("solid", fgColor=LIGHT_GREEN)

        date_range = (
            f"{get_column_letter(date_start)}{row_number}:"
            f"{get_column_letter(date_end)}{row_number}"
        )
        for offset, status in enumerate(STATUS_CODES):
            formula = f'=COUNTIF({date_range},"*{status}*")'
            if status == "I":
                formula += f'-COUNTIF({date_range},"LIBUR")'
            cell = sheet.cell(
                row_number,
                status_start + offset,
                formula,
            )
            cell.border = border
            cell.alignment = centered
            cell.number_format = "0"
            cell.fill = PatternFill("solid", fgColor=STATUS_FILLS[status])
    return last_student_row + 1


def _append_signature(sheet, row_number, report):
    generated = report["generated_at"]
    class_name = report["school_class"]["name"]
    homeroom_name = report.get("homeroom_name") or ""
    sheet.cell(row_number, 1, f"Bandung, {generated:%d-%m-%Y}")
    sheet.cell(row_number + 1, 1, "Mengetahui,")
    sheet.cell(row_number + 2, 1, "Kepala Sekolah SMPN 5 Baleendah")
    sheet.cell(row_number + 4, 1, PRINCIPAL["name"])
    sheet.cell(row_number + 5, 1, PRINCIPAL["rank"])
    sheet.cell(row_number + 6, 1, f'NIP. {PRINCIPAL["nip"]}')
    signature_column = max(6, sheet.max_column - 3)
    sheet.cell(row_number + 1, signature_column, f"Wali Kelas {class_name}")
    sheet.cell(
        row_number + 4,
        signature_column,
        homeroom_name if homeroom_name != "-" else "Nama:",
    )
    sheet.cell(row_number + 6, signature_column, "NIP: __________________________")
    for current_row in range(row_number, row_number + 7):
        sheet.cell(current_row, 1).alignment = Alignment(vertical="center")
        sheet.cell(current_row, signature_column).alignment = Alignment(
            vertical="center"
        )
    sheet.cell(row_number + 1, 1).font = Font(bold=True)
    sheet.cell(row_number + 1, signature_column).font = Font(bold=True)


def _subject_sheet_title(item, existing_titles):
    subject = re.sub(r"[:\\/?*\[\]]", " ", str(item["subject"])).strip("' ")
    subject = re.sub(r"\s+", " ", subject) or "Mata Pelajaran"
    initials = "".join(
        word[0].upper()
        for word in re.findall(r"[A-Za-z0-9]+", str(item.get("teacher_name", "")))
    )[:5] or "G"
    suffix = f"-{initials}"
    base = _trim_to_word_boundary(subject, 31 - len(suffix)).rstrip(" -'")
    candidate = f"{base}{suffix}"
    index = 2
    while candidate.casefold() in existing_titles:
        ending = f"-{index}"
        base = _trim_to_word_boundary(subject, 31 - len(suffix) - len(ending))
        base = base.rstrip(" -'")
        candidate = f"{base}{suffix}{ending}"
        index += 1
    return candidate


def _trim_to_word_boundary(value, limit):
    value = value[:limit]
    if len(value) < limit or " " not in value:
        return value
    return value.rsplit(" ", 1)[0]


def _gender_code(value):
    normalized = str(value or "").strip().upper()
    if normalized in {"L", "LAKI-LAKI", "LAKI - LAKI"}:
        return "L"
    if normalized in {"P", "PEREMPUAN"}:
        return "P"
    return ""


def _style_report_sheet(sheet):
    sheet.sheet_view.showGridLines = False


def _table_border():
    side = Side(style="thin", color=GRID)
    return Border(left=side, right=side, top=side, bottom=side)


def _set_column_widths(sheet, widths):
    for column, width in enumerate(widths, start=1):
        sheet.column_dimensions[get_column_letter(column)].width = width


def _autofit_columns(sheet, start_row, end_row, max_width):
    for column in range(1, sheet.max_column + 1):
        longest = max(
            (
                len(str(sheet.cell(row, column).value))
                for row in range(start_row, end_row + 1)
                if sheet.cell(row, column).value is not None
            ),
            default=0,
        )
        current_width = sheet.column_dimensions[get_column_letter(column)].width
        sheet.column_dimensions[get_column_letter(column)].width = min(
            max(current_width, longest + 2), max_width
        )


def _set_month_matrix_print_layout(sheet, last_column, last_row):
    sheet.sheet_properties.pageSetUpPr.fitToPage = True
    sheet.page_setup.orientation = "landscape"
    sheet.page_setup.fitToWidth = 1
    sheet.page_setup.fitToHeight = 0
    sheet.page_margins.left = 0.25
    sheet.page_margins.right = 0.25
    sheet.page_margins.top = 0.4
    sheet.page_margins.bottom = 0.4
    sheet.print_options.horizontalCentered = True
    sheet.print_area = f"A1:{get_column_letter(last_column)}{max(1, last_row)}"
    for column in range(1, last_column + 1):
        if column <= 3:
            sheet.column_dimensions[get_column_letter(column)].width = (
                (7, 16, 30)[column - 1]
            )
        elif column == 4:
            sheet.column_dimensions[get_column_letter(column)].width = 6
        else:
            sheet.column_dimensions[get_column_letter(column)].width = 5
