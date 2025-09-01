import os
import sys
import time
import json
import logging
from io import BytesIO

import requests
from tqdm import tqdm


# Настройка логирования: пишем в файл и в консоль
logging.basicConfig(
    level=logging.INFO,
    format='%(asctime)s - %(levelname)s - %(message)s',
    handlers=[
        logging.FileHandler('dog_app.log', encoding='utf-8'),
        logging.StreamHandler(sys.stdout)
    ]
)


def main():
    """
    Основная функция.
    Запрашивает токен и породу у пользователя,
    скачивает по одной картинке для каждой подпороды (или одну для основной),
    сохраняет изображения и метаданные (JSON) на Яндекс Диск,
    с прогресс-баром и логированием.
    """
    # Запрашиваем токен
    token = input('Введите ваш OAuth-токен Яндекс.Диска: ').strip()
    if not token:
        print("Токен не может быть пустым")
        sys.exit(1)

    headers = {'Authorization': f'OAuth {token}'}

    # Проверяем токен
    logging.info("Проверка токена...")
    response = requests.get('https://cloud-api.yandex.net/v1/disk', headers=headers)
    if response.status_code != 200:
        logging.error(f"Неверный или недействительный токен: {response.status_code}")
        print("Ошибка: токен недействителен. Проверьте и попробуйте снова.")
        sys.exit(1)
    logging.info("Токен подтверждён.")

    # Запрашиваем породу
    breed = input('Введите название породы на английском: ').strip().lower()
    if not breed:
        print("Ошибка: порода не может быть пустой.")
        sys.exit(1)
    logging.info(f"Получена порода: '{breed}'")

    # Получаем список пород
    response = requests.get('https://dog.ceo/api/breeds/list/all')
    if response.status_code != 200:
        logging.error("Не удалось подключиться к API dog.ceo")
        print("Ошибка: не удалось получить список пород.")
        sys.exit(1)

    breeds = response.json()['message']
    if breed not in breeds:
        print(f"Ошибка: порода '{breed}' не найдена.")
        if breeds:
            sample = ', '.join(list(breeds.keys())[:8]) + '...'
            print(f"Примеры допустимых пород: {sample}")
        sys.exit(1)

    # Создаём папку на диске
    folder_path = breed
    disk_url = 'https://cloud-api.yandex.net/v1/disk/resources'
    response = requests.put(disk_url, params={'path': folder_path}, headers=headers)
    if response.status_code in (200, 201):
        logging.info(f"Папка '{folder_path}' создана или уже существует")
    elif response.status_code == 409:
        logging.info(f"Папка '{folder_path}' уже существует")
    else:
        logging.error(f"Ошибка при создании папки: {response.status_code} — {response.text}")
        sys.exit(1)

    # Получаем изображения
    sub_breeds = breeds[breed]
    image_urls = []

    if sub_breeds:
        print(f"Найдено подпород: {len(sub_breeds)}. Загружаем по одной картинке.")
        for sub in sub_breeds:
            url = f'https://dog.ceo/api/breed/{breed}/{sub}/images/random'
            resp = requests.get(url)
            if resp.status_code == 200 and resp.json()['status'] == 'success':
                image_urls.append({'url': resp.json()['message'], 'sub_breed': sub})
    else:
        print(f"Подпород нет. Загружаем одну картинку породы '{breed}'.")
        url = f'https://dog.ceo/api/breed/{breed}/images/random'
        resp = requests.get(url)
        if resp.status_code == 200 and resp.json()['status'] == 'success':
            image_urls.append({'url': resp.json()['message'], 'sub_breed': None})

    if not image_urls:
        logging.error("Не удалось получить изображения.")
        print("Не удалось загрузить изображения. Проверьте подключение.")
        sys.exit(1)

    # Скачивание и загрузка
    results = []
    for item in image_urls:
        url = item['url']
        filename_from_url = url.split('/')[-1]
        filename = f"{breed}_{filename_from_url}"

        # Скачиваем с прогресс-баром (зелёный)
        dl_response = requests.get(url, stream=True)
        if dl_response.status_code != 200:
            logging.warning(f"Не удалось скачать: {url}")
            continue

        total_size = int(dl_response.headers.get('content-length', 0))
        buffer = bytearray()
        with tqdm(
            desc="Скачивание",
            total=total_size,
            unit='B',
            unit_scale=True,
            ncols=80,
            colour='green'
        ) as pbar:
            for chunk in dl_response.iter_content(1024):
                if chunk:
                    buffer.extend(chunk)
                    pbar.update(len(chunk))

        image_content = bytes(buffer)
        file_size = len(image_content)
        logging.info(f"Размер изображения: {file_size} байт")

        # Получаем ссылку для загрузки
        upload_url_response = requests.get(
            'https://cloud-api.yandex.net/v1/disk/resources/upload',
            headers=headers,
            params={'path': f'{folder_path}/{filename}'}
        )
        if upload_url_response.status_code != 200:
            logging.error(f"Ошибка получения ссылки для загрузки: {upload_url_response.text}")
            sys.exit(1)

        upload_url = upload_url_response.json()['href']

        # Выводим имя файла отдельно — чтобы не растягивать прогресс-бар
        print(f"Загрузка: {filename}")

        # Обёртка для прогресса при загрузке (синий)
        class ProgressFileWrapper:
            """
            Обёртка над файловым объектом для отслеживания прогресса загрузки.
            Используется с tqdm
            """
            def __init__(self, file_obj, total_size, desc="Загрузка"):
                self.file_obj = file_obj
                self.total_size = total_size
                self.desc = desc
                self.pbar = tqdm(
                    total=total_size,
                    unit='B',
                    unit_scale=True,
                    ncols=80,
                    colour='blue',
                    desc=desc
                )

            def read(self, size=-1):
                """Читает блок данных и обновляет прогресс-бар"""
                data = self.file_obj.read(size)
                if data:
                    self.pbar.update(len(data))
                return data

            def close(self):
                """Закрывает прогресс-бар"""
                self.pbar.close()

        file_data = BytesIO(image_content)
        wrapped_file = ProgressFileWrapper(file_data, file_size)

        # Отправляем с прогресс-баром
        try:
            result = requests.put(
                upload_url,
                files={'file': ('dog.jpg', wrapped_file, 'image/jpeg')}
            )
            if result.status_code in (200, 201):
                logging.info(f"Изображение успешно сохранено: {filename}")
            else:
                logging.error(f"Ошибка загрузки: {result.status_code} — {result.text}")
                sys.exit(1)
        finally:
            wrapped_file.close()

        # Сохраняем результат в отдельный JSON
        json_filename = f"{filename}.json"
        json_data = json.dumps({
            "filename": filename,
            "url": url,
            "sub_breed": item['sub_breed'],
            "uploaded": result.status_code in (200, 201),
            "size_bytes": file_size
        }, ensure_ascii=False, indent=4).encode('utf-8')

        json_buffer = BytesIO(json_data)
        json_upload_response = requests.get(
            'https://cloud-api.yandex.net/v1/disk/resources/upload',
            headers=headers,
            params={'path': f'{folder_path}/{json_filename}'}
        )
        if json_upload_response.status_code == 200:
            json_upload_url = json_upload_response.json()['href']
            requests.put(json_upload_url, data=json_data)
            logging.info(f"Сохранён метафайл: {json_filename}")

        results.append({
            "filename": filename,
            "url": url,
            "sub_breed": item['sub_breed'],
            "uploaded": result.status_code in (200, 201),
            "size_bytes": file_size
        })

    print(f"Готово. Обработано {len(results)} изображений.")


if __name__ == '__main__':
    main()