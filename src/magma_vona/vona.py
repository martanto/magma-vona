# Standard library imports
import json
import os
from datetime import datetime
from time import sleep

# Third party imports
import pandas as pd
import requests

# Project imports
import magma_vona
from magma_vona.const import URL_VONA
from magma_vona.utils import check_directory, save


class Vona:
    def __init__(
        self,
        token: str,
        volcano_code: str,
        start_date: str,
        end_date: str,
        current_dir: str = None,
        attempts: int = 10,
        timeout: int = 60,
        url_filter: str = None,
        verbose: bool = False,
        debug: bool = False,
    ):
        self.token = token
        self.volcano_code = volcano_code.upper()
        self.start_date = start_date
        self.end_date = end_date
        self.dates = f"{start_date}_{end_date}"

        self.attempts = attempts
        self.timeout = timeout

        self.url_filter = url_filter or URL_VONA

        self._validate()

        if current_dir is None:
            current_dir = os.getcwd()
        self.current_dir = current_dir
        self.output_dir, self.figures_dir, self.magma_dir = check_directory(current_dir)

        self.vona_dir = os.path.join(self.magma_dir, "vona")
        self.json_dir: str = os.path.join(self.vona_dir, "json")
        self.page_dir = os.path.join(self.json_dir, "pages", volcano_code, self.dates)
        self.csv_dir: str = os.path.join(self.vona_dir, "csv")
        self.excel_dir: str = os.path.join(self.vona_dir, "excel")

        self.headers = {
            "Authorization": "Bearer " + token,
            "Content-Type": "application/json",
        }

        self.filename = f"{self.volcano_code}_{self.start_date}_{self.end_date}"
        self.files: list[str] = []

        self.verbose = verbose
        self.debug = debug

        self.data = []

        print(f"Version: {magma_vona.__version__}")

    @property
    def df(self) -> pd.DataFrame:
        assert len(self.files) > 0, FileNotFoundError(
            f"❌ JSON per pages not found. Please download first."
        )

        for file in self.files:
            response = json.load(open(file))
            for _data in response["data"]:

                ash_intensity: list[str] = _data["ash_information"]["intensity"]
                color: list[str] = _data["ash_information"]["color"]
                directions: list[str] = _data["ash_information"]["directions"]

                data = {
                    "volcano_code": _data["volcano"]["code"],
                    "smithsonian_number": _data["volcano"]["number"],
                    "volcano": _data["volcano"]["name"],
                    "vona_id": _data["uuid"],
                    "notice_number": _data["notice_number"],
                    "issued": _data["datetime"]["utc"],
                    "current_color_code": _data["color_code"]["current"],
                    "previous_color_code": _data["color_code"]["previous"],
                    "column_height_meter": _data["ash_information"]["height_in_meter"],
                    "column_height_ft": _data["ash_information"]["height_in_ft"],
                    "column_height_above_sea_level_meter": _data["ash_information"][
                        "height_above_sea_level_in_meter"
                    ],
                    "column_height_above_sea_level_ft": _data["ash_information"][
                        "height_above_sea_level_in_ft"
                    ],
                    "ash_intensity": (
                        ", ".join(ash_intensity)
                        if len(ash_intensity) > 1
                        else ash_intensity[0]
                    ),
                    "color": ", ".join(color) if len(color) > 1 else color[0],
                    "directions": (
                        ", ".join(directions) if len(directions) > 1 else directions[0]
                    ),
                    "description": _data["share"]["description"],
                    "source": _data["share"]["url"],
                }

                self.data.append(data)

        return pd.DataFrame(self.data)

    def _validate(self) -> None:
        """Validating parameters.

        Returns:
            None

        Raises:
            ValueError: If parameters are invalid.
            IsADirectoryError: If directory does not exist.
        """
        assert datetime.fromisoformat(self.start_date), ValueError(
            "❌ Start date must be in ISO 8601 format (YYYY-MM-DD)"
        )

        assert datetime.fromisoformat(self.end_date), ValueError(
            "❌ End date must be in ISO 8601 format (YYYY-MM-DD)"
        )

        assert datetime.fromisoformat(self.start_date) <= datetime.fromisoformat(
            self.end_date
        ), ValueError("❌ Start date must be before end date")

    def _download(self, params: dict = None) -> dict | None:
        attempts = 0
        response = None

        payload: str = json.dumps(
            {
                "code": self.volcano_code.upper(),
                "start_date": self.start_date,
                "end_date": self.end_date,
                "is_descriptive": 1,
            }
        )

        while attempts < self.attempts:
            try:
                response = requests.request(
                    "GET",
                    self.url_filter,
                    headers=self.headers,
                    data=payload,
                    params=params,
                )

                if self.debug:
                    print(response.url)

                response = response.json()

                if len(response["data"]) == 0:
                    response = None
                    attempts += 1
                    continue

                if self.debug:
                    success = response.ok
                    code = response.status_code

                    if not success:
                        raise ValueError(
                            f"❌ [{code}] Unexpected response: {response.text}"
                        )

                    if "errors" in response.keys():
                        raise ValueError(f'❌ Download Error :: {response["errors"]}')

                    keys = ["data", "links", "meta"]

                    for key in keys:
                        if key not in response.keys():
                            raise KeyError(
                                f"❌ '{key}' not found in response :: {response}"
                            )

                    if len(response["data"]) == 0:
                        raise ValueError(
                            f"❌ No data found for {self.volcano_code} :: {response}"
                        )

                attempts = self.attempts
            except Exception as e:
                attempts += 1
                if attempts >= self.attempts:
                    raise ValueError(f"❌ Failed to download JSON :: {e}")

                sleep(self.timeout)
                if self.verbose:
                    print(f"ℹ️ Attempt {attempts+1}/{self.attempts} failed. Retrying...")

        return response

    def download_per_page(self, response: dict) -> list[str]:
        pages: list[str] = []
        last_page = response["last_page"]

        if last_page == 1:
            pass

        if self.verbose:
            print(f"ℹ️ Downloading from page 2 to {last_page}")
            print("=" * 60)

        for page in range(2, last_page + 1):
            # code_startDate_endDate_page.json
            # example: AWU_2025-01-01_2025-01-31_1.json
            filename = f"{self.filename}_{page}.json"
            json_per_page = os.path.join(self.page_dir, filename)

            if os.path.exists(json_per_page):
                if self.verbose:
                    print(f"✅ Skip. JSON for page #{page} exists :: {json_per_page}")
                pages.append(json_per_page)
                continue

            response = self._download({"page": page})
            save(json_per_page, response)

            pages.append(json_per_page)

            if self.verbose:
                print(f"✅ JSON for page #{page} downloaded :: {json_per_page}")

        self.files = self.files + pages
        return pages

    def download_first_page(self):
        os.makedirs(self.vona_dir, exist_ok=True)
        os.makedirs(self.json_dir, exist_ok=True)
        os.makedirs(self.page_dir, exist_ok=True)

        first_page_json = os.path.join(self.page_dir, f"{self.filename}_1.json")

        if os.path.isfile(first_page_json):
            if self.verbose:
                print(f"✅ JSON First Page exists :: {first_page_json}")
            self.files.append(first_page_json)
            return json.load(open(first_page_json))

        response = self._download()

        if response is None:
            raise ValueError("❌ Data response not found")

        save(first_page_json, response)

        if self.verbose:
            total = response["total"]
            print(f"ℹ️ Total Data :: {total}")
            print(f"✅ JSON First Page downloaded :: {first_page_json}")

        self.files.append(first_page_json)

        return response

    def download(self):
        first_page = self.download_first_page()
        self.download_per_page(first_page)

        if self.verbose:
            print("ℹ️ JSON Files :: ", len(self.files))

        return self
