from copy import deepcopy
import sys
import os
import getpass
from .models import Registry, BaseDataset, SkippedDataset
from pydantic import ValidationError
import pandas as pd
from pathlib import Path
import yaml
from ast_engine.config.settings import Settings


import logging
logger = logging.getLogger(__name__)

settings = Settings()

def get_credentials() -> tuple[str, str, str]:
    '''BCGW credentials from the settings module, falling back to a prompt.'''
    user = settings.oracle_user or input("BCGW username: ").strip()
    if settings.oracle_password:
        password = settings.oracle_password.get_secret_value()
    else:
        password = getpass.getpass("BCGW password: ")
    if settings.oracle_host and settings.oracle_database:
        host = f"{settings.oracle_host}:{settings.oracle_port}/{settings.oracle_database}"
    else:
        host = input("BCGW host/DSN (e.g. bcgw.bcgov:1521/idwprod1.bcgov): ").strip()
    if not (user and password and host):
        sys.exit("Missing BCGW credentials; aborting.")
    return user, password, host

def upload_to_s3(
    file_path: str | Path,
    bucket: str | None = None,
    access_id: str | None = None,
    access_key: str | None = None,
    endpoint_url: str | None = None,
    object_key: str | None = None,
    object_prefix: str | None = None,
) -> str:
    '''Upload a local file and return its s3:// bucket/key URI.'''
    import boto3

    path = Path(file_path)
    if not path.is_file():
        raise FileNotFoundError(f"File to upload does not exist: {path}")

    endpoint_url = endpoint_url or settings.results_s3_endpoint_url
    if not endpoint_url:
        raise ValueError("An S3 endpoint URL is required (endpoint_url or RESULTS_S3_ENDPOINT_URL).")

    bucket = bucket or settings.results_s3_bucket
    if not bucket:
        raise ValueError("An S3 bucket is required (bucket or RESULTS_S3_BUCKET).")

    key = object_key if object_key is not None else path.name
    if object_prefix:
        key = f"{object_prefix.rstrip('/')}/{key}"
    if not key or key.startswith("/"):
        raise ValueError("object_key must be a non-empty relative S3 key.")

    secret = access_key or (settings.results_s3_key.get_secret_value() if settings.results_s3_key else None)
    client = boto3.client(
        "s3",
        aws_access_key_id=access_id or settings.results_s3_access_id,
        aws_secret_access_key=secret,
        endpoint_url=endpoint_url or settings.results_s3_endpoint_url,
        use_ssl=settings.s3_use_ssl,
    )
    client.upload_file(Filename=str(path), Bucket=bucket, Key=key)
    return f"s3://{bucket}/{key}"

def load_yaml(file_path: Path, os_name:str|None = None) -> Registry:
    from os import name
    logger.debug(f"Loading YAML file {file_path}")
    if os_name not in ["posix", "nt"]:
        os_name = name
    with open(file_path, "r") as f:
        data = yaml.safe_load(f)
    registry = Registry(**data)
    if not registry.os == os_name:
        raise ValueError(f"Registry OS type {registry.os} does not match current OS {name}")
    return registry
def dump_yaml(registry: Registry, file_path: Path):
    logger.debug(f"Dumping YAML file {file_path}")
    with open(file_path, "w") as f:
        # by_alias=True so a where LogicalGroup is written with its 'and' / 'or'
        # keys (not the Python field names 'and_' / 'or_'); otherwise load_yaml
        # cannot parse the where back. Matches enrichment.build()'s dump.
        yaml.dump(registry.model_dump(mode="json",
                                      by_alias=True),
                                      f,
                                      sort_keys=False)

def short_reason(exc: Exception) -> str:
    '''Turn an error into one readable line for the build report.

    A validation error normally prints over several lines and repeats the whole
    spreadsheet row back at you. When you are looking for the cell to fix, only
    the message itself helps.
    '''
    if isinstance(exc, ValidationError):
        text = "; ".join(e.get("msg", "") for e in exc.errors() if e.get("msg"))
    else:
        text = f"{type(exc).__name__}: {exc}"
    text = " ".join(text.split())
    return text if len(text) <= 200 else text[:197] + "..."


def log_skipped(skipped: list[SkippedDataset], total: int) -> None:
    '''Log the datasets that could not be built, so a build never ends quietly.

    The build still finishes and the registry is still written - a couple of bad
    rows should not cost you the other sixty. What must not happen is the registry
    coming out short with nothing to show for it, so the same list is written into
    the registry itself under 'skipped'.
    '''
    if not skipped:
        logger.info("All %d datasets built", total)
        return
    logger.warning(
        "%d of %d datasets could not be built and are recorded as skipped:",
        len(skipped), total,
    )
    for item in skipped:
        logger.warning("    %s [%s] -> %s", item.name, item.stage, item.reason)


def hydrate_base_datasets(seed: list[dict]) -> tuple[list[BaseDataset], list[SkippedDataset]]:
    '''Hydrates a list of BaseDatasets from a dictionary

    Returns the datasets it could build and a list of the ones it could not. A bad
    row is skipped rather than stopping the build, so a couple of bad rows never
    cost you the rest of the spreadsheet - but the caller gets the list back so the
    skipped datasets can be recorded in the registry instead of quietly vanishing.

    The usual cause is a Definition_Query the parser does not understand
    (definition_to_where raises while the dataset is being validated), most often
    an ESRI-flavoured expression from a regional spreadsheet such as a date
    calculated with sysdate.
    -------------
    example:
    -------------
    seed = [
    {
        "name": "Mapsheet",
        "datasource": "WHSE_BASEMAPPING.BCGS_20K_GRID",
        "definition_query": "FCODE = 'RG90020000'",
        "aggregate_columns": ["MAP_TILE_DISPLAY_NAME"],
    },
    ]

    hydrated, skipped = hydrate_base_datasets(seed)
    '''
    logger.debug(f"Hydrating datasets: Count {len(seed)}")
    hydrated = []
    skipped: list[SkippedDataset] = []
    for item in seed:
        try:
            hydrated.append(BaseDataset(**item))
        except Exception as exc:
            skipped.append(SkippedDataset(
                name=str(item.get("name", "?")),
                datasource=str(item.get("datasource", "?")),
                stage="spreadsheet row",
                reason=short_reason(exc),
            ))
    return hydrated, skipped


def infer_operator(buffer_distance) -> dict:
    '''Tab 2 rule: turn the spreadsheet Buffer_Distance into an operator block.
    A blank or zero distance is an overlap (intersect); a positive distance is
    a within_distance buffer of that many metres. This is what keeps the buffer
    distance out of the dataset name string.

    Tab 2 only ever yields overlay or within_distance - the spreadsheet carries
    no k or tolerance. If Tab 2 datasets ever need nearest or adjacency, this is
    the function to revise (the operator model already supports all four types).'''
    if buffer_distance is None or pd.isna(buffer_distance) or float(buffer_distance) <= 0:
        return {"type": "overlay"}
    return {"type": "within_distance", "distance_m": float(buffer_distance)}


def ingest_spreadsheet(template: dict, inp_xlsx: str) -> list: # Or should the input be xlsx
    '''
    Ingest spreadsheet and create a dictionary to hydrate the base dataset
    This assumes a flat dictionary and does not recurse
    '''
    inp_df = pd.read_excel(inp_xlsx)
    dataset_list = []
    for index, row in inp_df.iterrows():
        row_dataset = {}
        if pd.notna(row["Featureclass_Name(valid characters only)"]):
            # do the lookup
            for key, value in template.items():
                if isinstance(value, list):
                    if key not in row_dataset.keys():
                        row_dataset[key] = []
                    for item in value:
                        if isinstance(item, str):
                            if pd.notna(row[item]):
                                    row_dataset[key].append(row[item])
                elif isinstance(value, str):
                    if pd.notna(row[value]):
                        row_dataset[key] = row[value]
                else:
                    logger.error(f"error {value} is not a string or a list")
            # Tab 2: derive the operator from the Buffer_Distance column
            # (blank/0 -> overlap, >0 -> within_distance).
            row_dataset["operator"] = infer_operator(row.get("Buffer_Distance"))
            # Append dataset to list
            dataset_list.append(row_dataset)
    return dataset_list

def path_translate(in_path:str, path_dict:dict|None = None) -> str:
    '''
    Translates paths from nt (windows) to posix (linux) or vice versa.
    This process currently gets applied to both file paths and database strings. It hasn't caused issues, but exclusion logic may be required in the future.
        in_path: the path to translate
        path_dict: string replaces to do
                    Usually to translate a windows share to a mount location on linux
                    ex: "\\\\network.share\\projects":"/mnt/projects"
    '''
    from os import name
    from os.path import dirname, exists
    if name == "nt":

        in_path = in_path.replace("/", "\\")
    elif name == "posix":

        if path_dict is not None:
            for old, new in path_dict.items():
                in_path = in_path.replace(old, new)
                in_path_lower = in_path.lower().replace(old.lower(), new)
                if not exists(dirname(in_path)):
                    if exists(dirname(in_path_lower)):
                        in_path = in_path_lower
        else:
            logger.warning("Warning: No path translation provided. Absolute paths may be invalid")
        in_path = in_path.replace("\\", "/")
    return in_path

def drive_map_loader(drive_map_path:str, delimiter:str= "|") -> dict:
    '''
    Loads and interpretes the drive mapping dictionary
        map_path: path to the .conf file
        delimiter: optional delimiter. Assumed delimiter is a pipe (|)

    Output: dictionary of share:mount_location


    '''
    conf_dict = {}
    with open(drive_map_path, "r") as f:
        for line in f:
            if line and not line.startswith("#"):
                key, value = line.split(delimiter, 1)
                conf_dict[key.strip()] = value.strip()

    return conf_dict

class RegistryBuilder():
    '''
    Accepts a list of registry datasets and builds up the metadata required
    Parameters:
    version (optional)
    os_type (optional)
    date (optional)
    id (internal)
    datasets (required)

    '''
    def __init__(self, datasets, version:str = "0.1", os_type:str|None = None, date = None,
                 skipped: list|None = None ):
        self.version = version
        self.os_type = os_type
        self.date = date
        self.datasets = datasets
        # Datasets from the spreadsheet that could not be built. They are written
        # into the registry so it says what it does not cover.
        self.skipped = skipped or []
    def enrich(self):
        '''
        Generate the values where applicable
        '''
        import uuid
        if self.os_type not in ["posix", "nt"]:
            from os import name
            self.os_type = name
        if self.date is None:
            from datetime import datetime
            self.date = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
        self.id = str(uuid.uuid4())
    def build(self) -> Registry:
        '''
        Build the registry object
        '''
        self.enrich()
        registry = Registry(
            version=self.version,
            os=self.os_type,
            date=self.date,
            id=self.id,
            datasets=self.datasets,
            skipped=self.skipped)
        return registry

def parquet_creator(input_data, output_folder):
    '''
    Creates a geoparquet file from the specified dataset.
    The dataset is converted to epsg 3005 before being written to the parquet file.
        input_data: the dataset to be written to the parquet file.
            This can be a shapfile, geodatabase, or oracle dataset.
        
        output_folder: folder where the parquet file will be created
    
    Returns the path to the geoparquet file.
    '''
    import geopandas as gpd
    import os
    import pyogrio

    from ast_engine.core.data_adapters.exceptions import DataAdapterError
    GEO_EXTENSIONS = (".gdb", ".gpkg", ".shp", ".geojson", ".kml", ".kmz")
    if "/" in input_data or "\\" in input_data or input_data.lower().endswith(GEO_EXTENSIONS):
        try:
            if ".gdb" in input_data.lower():
                gdb_part, layer_part = input_data.split(".gdb", 1)
                gdb_path = f"{gdb_part}.gdb"
                layer_part = layer_part.lstrip("/\\")
                layer_parts = Path(layer_part).parts
                if len(layer_parts) == 1:
                    featureclass = layer_parts[0]
                    layer_name = featureclass
                elif len(layer_parts) == 2:
                    feature_dataset, featureclass = layer_parts
                    layer_name = f"{feature_dataset}/{featureclass}" # why pull it apart and put back together?
                name = f"{Path(gdb_path).stem}_{'_'.join(layer_parts)}"
                gdf = gpd.read_file(gdb_path, layer=layer_name)
            else:
                gdf = gpd.read_file(input_data)
            gdf = gdf.to_crs(epsg=3005)
            # Calculate the bounding box for each geometry and add as columns to the GeoDataFrame.
            bounds = gdf.geometry.bounds
            gdf["xmin"] = bounds.minx.astype("float32")
            gdf["ymin"] = bounds.miny.astype("float32")
            gdf["xmax"] = bounds.maxx.astype("float32")
            gdf["ymax"] = bounds.maxy.astype("float32")
            gdf = gdf.sort_values(["xmin", "ymin"])

            output_path = os.path.join(output_folder, f"{os.path.splitext(os.path.basename(input_data))[0]}.parquet")
            gdf.to_parquet(output_path, index=None, compression="zstd")
        except (pyogrio.errors.DataSourceError, pyogrio.errors.DataLayerError) as e:
            raise DataAdapterError(str(e))
        return output_path
    else:
        return input_data


