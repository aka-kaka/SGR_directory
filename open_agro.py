from io import BytesIO
from itertools import product, cycle
import re
from typing import Optional, Callable, LiteralString, Any, TypeVar, Generic
from typing import overload, Union
import zipfile

import requests
import xmltodict

link_agrokhimikaty = (
    'http://opendata.mcx.ru/opendata/7708075454-agrokhimikaty'
    '/data-{pref}-0-structure-20250926.xml'
)

link_pestitsidy = (
    "http://opendata.mcx.ru/opendata/7708075454-pestitsidy"
    "/data-{pref}-0-structure-20250925.xml"
)

T = TypeVar('T')

SHEMA = {
    'pestitsidy': {
        'start': ['Pesticidy', 'items'],
        'sgr':  ['Nomer_gosudarstvennoy_registracii', 'item'],
        'agrochemistry': ['Naimenovanie', 'item'],
        'preparative_form': ['Preparativnaya_forma', 'item'],
        'registrant': ['Registrant', 'item'],
        'substances': ['fulldataset1', 'item', 'Deystvuyushee_veshestvo'],
        'ed_izmereniya_3': ['fulldataset2', 'item', 'Ed_Izveren_3'],
        'norma_primeneniya': ['fulldataset2', 'item', 'Norma_primeneniya'],
        'naznachenie': ['fulldataset3', 'item', 'naznachenie'],
    },
    'agrokhimikaty': {
        'start': ['OpenDataSet', 'agrokhimikaty'],
        'sgr':  ['rn'],
        'agrochemistry': ['preparat'],
        'preparative_form': None,
        'registrant': ['registrant'],
        'substances': None,
        'ed_izmereniya_3': None,
        'norma_primeneniya': ['fulldataset2', 'item', 'Doza_primeneniya'],
        'naznachenie': ['fulldataset1', 'item', 'Group'],
    }}


class AgroHandler(Generic[T]):
    def __init__(
        self, processors: Optional[list[Callable]] = None, **kwargs
    ):
        self.kwargs: dict[str, Any] = kwargs
        self.processors: list[Callable] = processors or []
        self.name: Optional[str] = None
        self._default: T = None  # type: ignore

    def __set_name__(self, owner: Any, name: str) -> None:
        self.name = f"_{name}"

    @overload
    def __get__(self, obj: None, objtype: Any) -> "AgroHandler[T]": ...

    @overload
    def __get__(self, obj: object, objtype: Any) -> T: ...

    def __get__(
        self, obj: Optional[object], objtype: Any = None
    ) -> Union["AgroHandler[T]", T]:

        if obj is None:
            return self
        return getattr(obj, self.name, self._default)

    def __set__(self, obj: object, value: T) -> None:
        processed_value = value
        for processor in self.processors:
            if not callable(processor):
                continue
            processed_value = processor(processed_value, **self.kwargs)
        setattr(obj, self.name, processed_value)

    def add_processor(self, processor_func: Callable) -> "AgroHandler[T]":
        """Добавить новый обработчик"""
        self.processors.append(processor_func)
        return self


def text_pattern_search(
    text: Optional[str] = None,
    pattern: Optional[LiteralString] = None,
    ignorecase: bool = False,
    **kwargs
):
    if text is None:
        return text
    if not pattern:
        pattern = r"(.*?)марки"  # Fixed: pattern should be a list
    match = re.search(
        pattern if pattern else "",
        text, re.IGNORECASE if ignorecase else 0
    )
    if match:
        return match.group(1)
    return text


def text_strip(text: Optional[str] = None, strip_text='., ', **kwargs):
    if not text:
        return text
    return text.strip(strip_text)


def get_naznachenie(data_list, **kwargs):
    data, fields = data_list
    result = []
    if not fields:
        if isinstance(data, list):
            result.extend(data)
        else:
            result.append(data)

        return result
    if isinstance(data, list):
        for i in data:
            result.extend(get_naznachenie([i, fields]))
    if isinstance(data, dict):
        for n, i in enumerate(fields):
            if i in data:
                result.extend(get_naznachenie([data[i], fields[n + 1:]]))
        return result
    return result


def text_join(text, **kwargs):
    return ', '.join(text)


class Agrochemistry:
    registration_number: AgroHandler[Optional[str]] = AgroHandler(
        processors=[
            lambda x: x.strip() if x else None
        ]
    )
    agrochemistry: AgroHandler[Optional[str]] = AgroHandler(
        processors=[
            get_naznachenie, text_join,
            text_pattern_search, text_strip,
        ],
        pattern=r"(.*?)марки",
        ignorecase=True,
    )
    preparative_form: AgroHandler[Optional[str]] = AgroHandler(
        processors=[get_naznachenie]
    )
    naznachenie: AgroHandler[Optional[str]] = AgroHandler(
        processors=[get_naznachenie]
    )
    substances: AgroHandler[Optional[str]] = AgroHandler(
        processors=[get_naznachenie]
    )
    registrant: AgroHandler[Optional[str]] = AgroHandler(
        processors=[get_naznachenie]
    )
    ed_izmereniya_3: AgroHandler[Optional[str]] = AgroHandler(
        processors=[get_naznachenie]
    )
    norma_primeneniya: AgroHandler[Optional[str]] = AgroHandler(
        processors=[get_naznachenie]
    )

    def to_dataframe_row(self) -> dict[str, Any]:
        """Подготавливает строку для DataFrame"""
        return {
            'sgr': self.registration_number,
            'p_agrochemistry': self.agrochemistry,
            'p_preparative_form': self.preparative_form,
            'p_naznachenie': self.naznachenie,
            'p_substances': self.substances,
            'p_registrant': self.registrant,
            'p_ed_izmereniya_3': self.ed_izmereniya_3,
            'p_norma_primeneniya': self.norma_primeneniya
        }


def split_part(parsts_list: list[str]):
    parts = []
    for i in parsts_list:
        i = i.strip('()')
        parts.extend(s for s in i.split(',') if s)
    return parts


def splits_sgr(sgr):
    res = []

    for part in sgr.split('-',):
        if part.startswith('('):
            res.append(split_part(part.split(')')))
        elif part.endswith(')'):
            res.append(split_part(part.split('(')))
        else:
            res.append([part])
    return map('-'.join, product(*res))


def parsing_sgr(string):
    result = []
    br, start, n = 0, 0, 0

    for n, i in enumerate(string):
        if i == '(':
            br += 1
        elif i == ')':
            br -= 1
        elif i == ',' and br == 0:
            result.extend(splits_sgr(string[start: n]))
            start = n + 1
    if string and start < n + 1:
        result.extend(splits_sgr(string[start:]))
    return result


def get_reg_num(hash_reg: dict[str, Any], r_n: str):
    registration_number = ''
    if r_n not in hash_reg:
        hash_reg[r_n] = cycle(
            [i.strip() for i in parsing_sgr(r_n) if i.strip()]
        )
    registration_number = next(hash_reg[r_n])
    return registration_number, hash_reg


def get_data_dic(prefix):
    for sourse, df in requests_data_dic(
        link_agrokhim=link_agrokhimikaty.format(pref=prefix),
        link_pest=link_pestitsidy.format(pref=prefix)
    ):
        yield sourse, df


def requests_data_dic(link_agrokhim, link_pest):
    for sourse, link in {
        'agrokhimikaty': link_agrokhim, 'pestitsidy': link_pest
    }.items():
        if link is None:
            continue
        elif (response := requests.get(link)).status_code == 200:
            content = response.content
            if response.content[:5] == b'<?xml':
                df = xmltodict.parse(BytesIO(content))
            else:
                with zipfile.ZipFile(BytesIO(response.content)) as z:
                    # Получаем имя первого файла
                    xml_filename = z.namelist()[0]
                    print(f"Читаем {xml_filename}")
                    with z.open(xml_filename) as xml_file:
                        df = xmltodict.parse(xml_file.read())
            yield sourse, df
        else:
            print(response.status_code)


# Функция для импорта данных из пестицидов
def import_agrochem_data(chem_data, shema_key) -> list[Agrochemistry]:
    """Импортирует данные о пестицидах"""

    hash_reg = {}
    result = []
    field_dick = SHEMA[shema_key]
    pesticidy_list = get_naznachenie([chem_data, field_dick['start']])
    for item in pesticidy_list:
        base_data = Agrochemistry()
        # Извлекаем нужные поля
        r_n = ", ".join(get_naznachenie(
            [item, field_dick['sgr']]
        ))
        base_data.registration_number, hash_reg = get_reg_num(hash_reg, r_n)
        for _key_, value in field_dick.items():
            if value and not getattr(base_data, _key_, 1):
                setattr(base_data, _key_, [item, field_dick[_key_]])

        result.append(base_data)

    print(f"Импортировано {len(result)} записей")
    return result


if __name__ == "__main__":
    tmp_result = []
    for key, values in get_data_dic(20260217):
        print(key)
        if key in SHEMA:
            tmp_result.extend(import_agrochem_data(values, key))
        else:
            print(f'{key=} not in SHEMA:')
