"""Official teacher and homeroom seed source supplied by the school administrator."""

TEACHERS = [
    ("ASEP KOSASIH", "NIP", "197202142008011001"),
    ("ADI IRAWAN", "NIP", "198104242014101001"),
    ("RAVI ABDURAHMAN", "NIP", "198504252023211007"),
    ("NENI NURAENI", "NIP", "198202012009012001"),
    ("RIADI MUAD", "NIP", "197405052022211006"),
    ("SANI FIRDAUS NUGRAHA", "NIP", "199007052023211001"),
    ("ROSITI", "NIP", "197110142023212001"),
    ("MULYANA", "NIP", "198609072023211004"),
    ("RANTI MARANTIKA DEWI", "NIP", "198304282023212009"),
    ("SITI MAESAROH", "NIP", "198712122023212014"),
    ("AFNI PURNAMA", "NIP", "198704142023212016"),
    ("OSA SAKTIANI", "NIP", "199310012023212016"),
    ("WINA EKA SAPARINI", "NIP", "198810012023212017"),
    ("IKHSAN PURWANA FAJARSYAH", "NIP", "198008052024211001"),
    ("NETI NUR HANIYYAH", "NIP", "199408282024212006"),
    ("CECEP KOSWARA", "NIP", "196805312008011002"),
    ("ROSTINI", "NIP", "196711061992122002"),
    ("IIS MARISHA RAHAYUNIE", "NIP", "199803022024212014"),
    ("MOMOH", "NIP", "196802111993032003"),
    ("AGNIA SABILA KURNIAWAN", "NIP", "200105292025212034"),
    ("ISNAINI TRI FAUZIYAH", "NIP", "199903222025212058"),
    ("AHMAD FAHMI", "NUPTK", "1238774675130120"),
    ("RAKA MEI SUGENG PRAYOGA", "NIP", "199905122025211059"),
    ("RANDI PRATAMA", "NUPTK", "2341772673130353"),
    ("DIANA WULANDARI", "NUPTK", "0533772673230293"),
    ("FITRA KHOERULNISHA", "NUPTK", "8538775676230122"),
    ("SRI MULYAWATI", "NUPTK", "7238764665230273"),
    ("TAUFIK YUSUP", "NUPTK", "4834772673130322"),
    ("SARAH RAUDHATUL A", "NUPTK", "9360778679230013"),
    ("FAADZ HAQQI AL MAZHAR", "NUPTK", "198705301001"),
    ("SANIA DILLATUL UMMAH", "NUPTK", "2145778679230143"),
]
TEACHER_NAMES_BY_IDENTITY = {
    identity: name for name, _identity_type, identity in TEACHERS
}

# Approved spelling updates from the latest teacher list, keyed by identity number.
OFFICIAL_NAME_CORRECTIONS = {
    "196711061992122002": ("ROSTITI", "ROSTINI"),
    "9360778679230013": ("SARAH RAUDHATUL AN", "SARAH RAUDHATUL A"),
    "200105292025212034": ("AGHNIA SABILA KURNIAWAN", "AGNIA SABILA KURNIAWAN"),
    "199903222025212058": ("ISNAENI", "ISNAINI TRI FAUZIYAH"),
    "4834772673130322": ("TAUFIK YUSUF", "TAUFIK YUSUP"),
    "198705301001": ("FAAZ HAQQI A", "FAADZ HAQQI AL MAZHAR"),
}

HOMEROOM_TEACHERS = [
    ("199803022024212014", "7A", "Iis Marisha Rahayunie, S.Pd."),
    ("199408282024212006", "7B", "Neti Nur Haniyyah, S.Pd."),
    ("0533772673230293", "7C", "Diana Wulandari, S.Tr.Sn."),
    ("198304282023212009", "7D", "Ranti Marantika Dewi, S.Pd."),
    ("197110142023212001", "7E", "Rositi, S.Pd.I."),
    ("197405052022211006", "7F", "Riadi Muad, S.Pd."),
    ("7238764665230273", "8A", "Sri Muliyawati, S.Pd.I."),
    ("4834772673130322", "8B", "Taufik Yusup, S.Pd."),
    ("2341772673130353", "8C", "Randi Pratama, S.Pd."),
    ("198810012023212017", "8D", "Wina Eka Saparini, S.Si."),
    ("199007052023211001", "8E", "Sani Firdaus Nugraha, S.St."),
    ("199310012023212016", "8F", "Osa Saktiani, S.Pd."),
    ("198712122023212014", "8G", "Siti Maesaroh, S.Pd."),
    ("198609072023211004", "9A", "Mulyana, M.Pd."),
    ("200105292025212034", "9B", "Agnia Sabila Kurniawan, S.Pd."),
    ("8538775676230122", "9C", "Fitra Khoerulnisha, S.Pd."),
    ("198704142023212016", "9D", "Afni Purnama, S.Pd."),
    ("199905122025211059", "9E", "Raka Mei Sugeng Prayoga, S.Pd."),
    ("2145778679230143", "9F", "Sania Dillatul Ummah, S.Pd."),
]

PRINCIPAL = {
    "name": "H. Asep Kosasih, M.Pd.",
    "rank": "Pembina, IV/a",
    "nip": "19720214 200801 1 001",
}

CLASSES = [f"{grade}{section}" for grade, count in ((7, 6), (8, 7), (9, 6))
           for section in "ABCDEFG"[:count]]

SUBJECTS = [
    ("BK", "BK"),
    ("BAHASA_INDONESIA", "Bahasa Indonesia"),
    ("BAHASA_INGGRIS", "Bahasa Inggris"),
    ("BAHASA_SUNDA", "Bahasa Sunda"),
    ("IPA", "IPA"),
    ("IPS", "IPS"),
    ("INFORMATIKA", "Informatika"),
    ("MATEMATIKA", "Matematika"),
    ("PABP", "PABP"),
    ("PJOK", "PJOK"),
    ("PENDIDIKAN_PANCASILA", "Pendidikan Pancasila"),
    ("PRAKARYA", "Prakarya"),
    ("SENI_BUDAYA", "Seni Budaya"),
]

# Nama panggilan yang muncul pada jadwal KBM; bukan akun login terpisah.
TEACHER_SCHEDULE_ALIASES = {
    "ADI": "198104242014101001",
    "RAVI": "198504252023211007",
    "IKHSAN": "198008052024211001",
    "IIS": "199803022024212014",
    "NETI": "199408282024212006",
    "MULYANA": "198609072023211004",
    "NENI": "198202012009012001",
    "CECEP": "196805312008011002",
    "ROSTINI": "196711061992122002",
    "MOMOH": "196802111993032003",
    "RIADI": "197405052022211006",
    "ROSITI": "197110142023212001",
    "SANI": "199007052023211001",
    "RANTI": "198304282023212009",
    "SITI": "198712122023212014",
    "AFNI": "198704142023212016",
    "OSA": "199310012023212016",
    "WINA": "198810012023212017",
    "RAKA": "199905122025211059",
    "SRI": "7238764665230273",
    "SARAH": "9360778679230013",
    "FITRA": "8538775676230122",
    "DIANA": "0533772673230293",
    "TAUFIK": "4834772673130322",
    "RANDI": "2341772673130353",
    "SANIA": "2145778679230143",
    "LIA": "7238764665230273",
    "AGNIA": "200105292025212034",
    "ISNA": "199903222025212058",
    "FAADZ": "198705301001",
    "FAHMI": "1238774675130120",
}

OFFICIAL_SHIFT_CLASSES = {
    "PAGI": ("7A", "7B", "7C", "7D", "9A", "9B", "9C", "9D", "9E", "9F"),
    "SIANG": ("7E", "7F", "8A", "8B", "8C", "8D", "8E", "8F", "8G"),
}

OFFICIAL_PERIOD_TIMES = {
    "PAGI": {
        1: {
            1: ("07:15", "07:50"), 2: ("07:50", "08:25"),
            3: ("08:25", "09:00"), 4: ("09:00", "09:35"),
            5: ("10:10", "10:45"), 6: ("10:45", "11:20"),
            7: ("11:20", "11:55"),
        },
        2: {
            1: ("06:30", "07:05"), 2: ("07:05", "07:40"),
            3: ("07:40", "08:15"), 4: ("08:15", "08:50"),
            5: ("08:50", "09:25"), 6: ("10:00", "10:35"),
            7: ("10:35", "11:10"),
        },
        3: {
            1: ("07:15", "07:50"), 2: ("07:50", "08:25"),
            3: ("08:25", "09:00"), 4: ("09:00", "09:35"),
            5: ("10:10", "10:45"), 6: ("10:45", "11:20"),
            7: ("11:20", "11:55"),
        },
        4: {
            1: ("07:15", "07:50"), 2: ("07:50", "08:25"),
            3: ("08:25", "09:00"), 4: ("09:00", "09:35"),
            5: ("10:10", "10:45"), 6: ("10:45", "11:20"),
            7: ("11:20", "11:55"),
        },
        5: {
            1: ("07:40", "08:15"), 2: ("08:15", "08:50"),
            3: ("08:50", "09:25"), 4: ("10:00", "10:35"),
        },
    },
    "SIANG": {
        1: {
            1: ("12:35", "13:05"), 2: ("13:05", "13:35"),
            3: ("13:35", "14:05"), 4: ("14:05", "14:35"),
            5: ("15:00", "15:30"), 6: ("15:30", "16:00"),
            7: ("16:00", "16:30"), 8: ("16:30", "17:00"),
        },
        2: {
            1: ("13:20", "13:50"), 2: ("13:50", "14:20"),
            3: ("14:20", "14:50"), 4: ("15:15", "15:45"),
            5: ("15:45", "16:15"), 6: ("16:15", "16:45"),
        },
        3: {
            1: ("12:35", "13:05"), 2: ("13:05", "13:35"),
            3: ("13:35", "14:05"), 4: ("14:05", "14:35"),
            5: ("15:00", "15:30"), 6: ("15:30", "16:00"),
            7: ("16:00", "16:30"),
        },
        4: {
            1: ("12:35", "13:05"), 2: ("13:05", "13:35"),
            3: ("13:35", "14:05"), 4: ("14:05", "14:35"),
            5: ("15:00", "15:30"), 6: ("15:30", "16:00"),
        },
        5: {
            1: ("13:00", "13:30"), 2: ("13:30", "14:00"),
            3: ("14:25", "14:55"), 4: ("14:55", "15:25"),
        },
    },
}

_TIMETABLE_SUBJECTS = frozenset({
    "PABP", "B.INDO", "B.INGGRIS", "MTK", "IPS", "IPA", "PANCASILA",
    "INFOR", "SENBUD", "B.SUNDA", "PJOK", "PRAKARYA", "BK",
})
OFFICIAL_CLASS_SUBJECTS = {
    **{
        class_name: _TIMETABLE_SUBJECTS - {"PRAKARYA"}
        for class_name in ("7A", "7B", "7C", "7D")
    },
    **{
        class_name: _TIMETABLE_SUBJECTS - {"SENBUD"}
        for class_name in ("9A", "9B", "9C", "9D", "9E", "9F")
    },
    **{
        class_name: _TIMETABLE_SUBJECTS - {"BK", "PRAKARYA"}
        for class_name in ("7E", "7F")
    },
    **{
        class_name: _TIMETABLE_SUBJECTS - {"BK", "SENBUD"}
        for class_name in ("8A", "8B", "8C", "8D", "8E", "8F", "8G")
    },
}
