import json
import plistlib
import re
import requests
import os
from datetime import datetime
from urllib.parse import quote

def prepare_description(text):
    text = re.sub('<[^<]+?>', '', text) # Remove HTML tags
    text = re.sub(r'#{1,6}\s?', '', text) # Remove markdown header tags
    text = re.sub(r'\*{2}', '', text) # Remove all occurrences of two consecutive asterisks
    text = re.sub(r'(?<=\r|\n)-', '•', text) # Only replace - with • if it is preceded by \r or \n
    text = re.sub(r'`', '"', text) # Replace ` with "
    text = re.sub(r'\r\n\r\n', '\r \n', text) # Replace \r\n\r\n with \r \n (avoid incorrect display of the description regarding paragraphs)
    return text

def fetch_latest_release(repo_url, is_nightly: bool):
    api_url = f"https://api.github.com/repos/{repo_url}/releases"
    params = {"per_page": 100}
    latest = None
    while api_url:
        response = requests.get(api_url, params=params, timeout=30)
        response.raise_for_status()
        for release in response.json():
            if release["draft"]:
                continue
            if release["tag_name"] == "nightly":
                if is_nightly:
                    return [release]
                continue
            if is_nightly or release["prerelease"] or not stable_ipa_names(release):
                continue
            if latest is None or release["published_at"] > latest["published_at"]:
                latest = release
        api_url = response.links.get("next", {}).get("url")
        params = None
    return [latest] if latest else []


def stable_ipa_names(release):
    return {
        asset["name"] for asset in release["assets"]
        if asset["name"] in {"LiveContainer.ipa", "LiveContainer+SideStore.ipa"}
        and asset["state"] == "uploaded" and asset["size"] > 0
    }


def fetch_seed_json(url, local_fallback):
    """Load the previously published source JSON, falling back to the in-repo copy.

    Each run seeds itself from the JSON attached to the "1.0" release so version history
    accumulates. A fresh fork has no such release yet, so fall back to the checked-in file
    rather than failing the job on a 404.
    """
    response = requests.get(url, timeout=30)
    if response.status_code == 404:
        print(f"No published feed at {url}; seeding from {local_fallback}.")
        with open(local_fallback, "r", encoding="utf-8") as handle:
            return json.load(handle)

    response.raise_for_status()
    return response.json()


def get_file_size(url):
    try:
        response = requests.head(url)
        response.raise_for_status()
        return int(response.headers.get('Content-Length', 0))
    except requests.RequestException as e:
        print(f"Error getting file size: {e}")
        return 194586

def update_json_file_release(repo_url, json_file, latest_release, full_version):
    if isinstance(latest_release, list) and latest_release:
        latest_release = latest_release[0]
    else:
        print("Error getting latest release")
        return

    data = fetch_seed_json(
        f"https://github.com/{repo_url}/releases/download/1.0/apps.json", json_file)

    app = data["apps"][0]


    version = re.search(r"(\d+\.\d+\.\d+)", full_version).group(1)
    version_date = latest_release["published_at"]
    date_obj = datetime.strptime(version_date, "%Y-%m-%dT%H:%M:%SZ")

    description = prepare_description(latest_release["body"] or "")

    assets = latest_release.get("assets", [])
    download_url = None
    size = None
    for asset in assets:
        if asset["name"] == f"LiveContainer.ipa":
            download_url = asset["browser_download_url"]
            size = asset["size"]
            break

    if download_url is None or size is None:
        print("Error: IPA file not found in release assets.")
        return

    version_entry = {
        "version": version,
        "date": version_date,
        "localizedDescription": description,
        "downloadURL": download_url,
        "size": size
    }

    duplicate_entries = [item for item in app["versions"] if item["version"] == version]
    if duplicate_entries:
        app["versions"].remove(duplicate_entries[0])

    app["versions"].insert(0, version_entry)

    app.update({
        "version": version,
        "versionDate": version_date,
        "versionDescription": description,
        "downloadURL": download_url,
        "size": size
    })

    if "news" not in data:
        data["news"] = []

    news_identifier = f"release-{full_version}"
    date_string = date_obj.strftime("%d/%m/%y")
    news_entry = {
        "appID": "com.kdt.livecontainer",
        "caption": f"Update of LiveContainer just got released!",
        "date": latest_release["published_at"],
        "identifier": news_identifier,
        "imageURL": "https://raw.githubusercontent.com/LiveContainer/LiveContainer/main/screenshots/release.png",
        "notify": True,
        "tintColor": "#0784FC",
        "title": f"{full_version} - LiveContainer  {date_string}",
        "url": latest_release["html_url"]
    }

    news_entry_exists = any(item["identifier"] == news_identifier for item in data["news"])
    if not news_entry_exists:
        data["news"].append(news_entry)

    try:
        with open(json_file, "w") as file:
            json.dump(data, file, indent=2)
        print("JSON file updated successfully.")
    except IOError as e:
        print(f"Error writing to JSON file: {e}")
        raise

def update_json_file_nightly(json_file, nightly_release):
    if isinstance(nightly_release, list) and nightly_release:
        nightly_release = next((item for item in nightly_release if item["tag_name"] == "nightly"), None)
    else:
        print("Error getting nightly release")
        return

    try:
        with open(json_file, "r") as file:
            data = json.load(file)
    except json.JSONDecodeError as e:
        print(f"Error reading JSON file: {e}")
        data = {"apps": []}
        raise

    app = data["apps"][0]

    with open("Resources/Info.plist", 'rb') as infile:
        info_plist = plistlib.load(infile)
    full_version = info_plist["CFBundleVersion"]
    tag = nightly_release["tag_name"]
    version = re.search(r"(\d+\.\d+\.\d+)", full_version).group(1)
    version_date = nightly_release["published_at"]
    date_obj = datetime.strptime(version_date, "%Y-%m-%dT%H:%M:%SZ")

    nightly_link = os.environ.get("NIGHTLY_LINK", "")
    commit_sha = os.environ.get("commit_sha", "")[:7]
    commit_msg = os.environ.get("commit_msg", "").strip()

    repo_url = os.environ.get("GITHUB_REPOSITORY") or "LiveContainer/LiveContainer"
    description = f"""\
Nightly build from [{commit_sha}](https://github.com/{repo_url}/commit/{commit_sha}):\
 {commit_msg}

This is a nightly release [created automatically with GitHub Actions workflow]({nightly_link}).
"""
    description = prepare_description(description)

    assets = nightly_release.get("assets", [])
    download_url = None
    size = None
    for asset in assets:
        if asset["name"] == f"LiveContainer.ipa":
            download_url = asset["browser_download_url"]
            size = asset["size"]
            break

    if download_url is None or size is None:
        print("Error: IPA file not found in release assets.")
        return

    version_entry = {
        "version": version,
        "date": version_date,
        "localizedDescription": description,
        "downloadURL": download_url,
        "size": size,
        "commit": commit_sha,
        "headline": commit_msg
    }

    app["versions"].clear()
    app["versions"].append(version_entry)

    app.update({
        "version": version,
        "versionDate": version_date,
        "versionDescription": description,
        "downloadURL": download_url,
        "size": size,
        "commit": commit_sha,
        "headline": commit_msg
    })

    data["news"] = []

    try:
        with open(json_file, "w") as file:
            json.dump(data, file, indent=2)
        print("JSON file updated successfully.")
    except IOError as e:
        print(f"Error writing to JSON file: {e}")
        raise

def update_json_file_release_ss_lc(repo_url, json_file, latest_release, is_nightly: bool, full_version=None):
    if isinstance(latest_release, list) and latest_release:
        latest_release = latest_release[0]
    else:
        print("Error getting latest release")
        return

    data = fetch_seed_json(
        f"https://github.com/{repo_url}/releases/download/1.0/apps_ss_lc.json", json_file)

    app = data["apps"][0]

    if full_version is None:
        with open("Resources/Info.plist", "rb") as infile:
            full_version = plistlib.load(infile)["CFBundleVersion"]

    version = re.search(r"(\d+\.\d+\.\d+)", full_version).group(1)
    version_date = latest_release["published_at"]
    date_obj = datetime.strptime(version_date, "%Y-%m-%dT%H:%M:%SZ")

    commit_sha = os.environ.get("commit_sha", "")[:7]
    commit_msg = os.environ.get("commit_msg", "").strip()

    description = f"""\
Nightly build from [{commit_sha}](https://github.com/{repo_url}/commit/{commit_sha}):\
 {commit_msg}
    """
    if not is_nightly:
        description = prepare_description(latest_release["body"] or "")
    assets = latest_release.get("assets", [])
    download_url = None
    size = None
    for asset in assets:
        if asset["name"] == f"LiveContainer+SideStore.ipa":
            download_url = asset["browser_download_url"]
            size = asset["size"]
            break

    if download_url is None or size is None:
        print("Error: IPA file not found in release assets.")
        return

    version_entry = {
        "version": version,
        "date": version_date,
        "localizedDescription": description,
        "downloadURL": download_url,
        "size": size
    }

    if not is_nightly:
        duplicate_entries = [item for item in app["versions"] if item["version"] == version]
        if duplicate_entries:
            app["versions"].remove(duplicate_entries[0])

        app["versions"].insert(0, version_entry)

        app.update({
            "version": version,
            "versionDate": version_date,
            "versionDescription": description,
            "downloadURL": download_url,
            "size": size
        })
        channels = app['releaseChannels']
        for channel in channels:
            if channel['track'] != 'stable':
                continue
            channel['releases'] = app["versions"]


        if "news" not in data:
            data["news"] = []

        news_identifier = f"release-{full_version}"
        date_string = date_obj.strftime("%d/%m/%y")
        news_entry = {
            "appID": "com.kdt.livecontainer",
            "caption": f"Update of LiveContainer just got released!",
            "date": latest_release["published_at"],
            "identifier": news_identifier,
            "imageURL": "https://raw.githubusercontent.com/LiveContainer/LiveContainer/main/screenshots/release.png",
            "notify": True,
            "tintColor": "#0784FC",
            "title": f"{full_version} - LiveContainer  {date_string}",
            "url": latest_release["html_url"]
        }

        news_entry_exists = any(item["identifier"] == news_identifier for item in data["news"])
        if not news_entry_exists:
            data["news"].append(news_entry)
    else:
        channels = app['releaseChannels']
        for channel in channels:
            if channel['track'] != 'nightly':
                continue
            channel['releases'] = [version_entry]
    try:
        with open(json_file, "w") as file:
            json.dump(data, file, indent=2)
        print("JSON file updated successfully.")
    except IOError as e:
        print(f"Error writing to JSON file: {e}")
        raise


def main():
    # Read the repository from the Actions environment instead of hardcoding upstream.
    # In a fork the hardcoded value would publish a source pointing at upstream's IPA,
    # so users would silently install stock LiveContainer instead of this build.
    repo_url = os.environ.get("GITHUB_REPOSITORY") or "LiveContainer/LiveContainer"
    print(f"Publishing source for repository: {repo_url}")
    is_nightly = "NIGHTLY_LINK" in os.environ

    releases = fetch_latest_release(repo_url, is_nightly)
    if is_nightly:
        update_json_file_nightly("./.github/apps_nightly.json", releases)
        update_json_file_release_ss_lc(repo_url, "./.github/apps_ss_lc.json", releases, True)
        return

    files = []
    if releases:
        release = releases[0]
        print(f"Selected stable release {release['tag_name']}.")
        tag = quote(release["tag_name"], safe="")
        plist_url = f"https://raw.githubusercontent.com/{repo_url}/refs/tags/{tag}/Resources/Info.plist"
        response = requests.get(plist_url, timeout=30)
        response.raise_for_status()
        full_version = plistlib.loads(response.content)["CFBundleVersion"]
        assets = stable_ipa_names(release)
        if "LiveContainer.ipa" in assets:
            update_json_file_release(repo_url, "./.github/apps.json", releases, full_version)
            files.append(".github/apps.json")
        if "LiveContainer+SideStore.ipa" in assets:
            update_json_file_release_ss_lc(repo_url, "./.github/apps_ss_lc.json", releases, False, full_version)
            files.append(".github/apps_ss_lc.json")
    else:
        print("No published stable release with a supported IPA. Skipping feed publication.")

    if output := os.environ.get("GITHUB_OUTPUT"):
        with open(output, "a", encoding="utf-8") as handle:
            print("files<<EOF", *files, "EOF", sep="\n", file=handle)


if __name__ == "__main__":
    main()
