#!/usr/bin/env python
# Copyright 2019 Google LLC
#
# Licensed under the Apache License, Version 2.0 (the "License");
# you may not use this file except in compliance with the License.
# You may obtain a copy of the License at
#
#     https://www.apache.org/licenses/LICENSE-2.0
#
# Unless required by applicable law or agreed to in writing, software
# distributed under the License is distributed on an "AS IS" BASIS,
# WITHOUT WARRANTIES OR CONDITIONS OF ANY KIND, either express or implied.
# See the License for the specific language governing permissions and
# limitations under the License.
"""This example generates keyword ideas from a list of seed keywords."""

# Central backend log, see rat-backend/rat_logging.py
import os as _os
import sys as _sys
_RAT_BACKEND = _os.path.abspath(_os.path.join(_os.path.dirname(__file__), ".."))
if _RAT_BACKEND not in _sys.path:
    _sys.path.insert(0, _RAT_BACKEND)
from rat_logging import get_logger as _get_logger
rat_log = _get_logger("query_sampler")



import argparse
import sys
from google.ads.googleads.client import GoogleAdsClient
from google.ads.googleads.errors import GoogleAdsException

# importing module
import sys
import os
import inspect

currentdir = os.path.dirname(os.path.abspath(inspect.getfile(inspect.currentframe())))
parentdir = os.path.dirname(currentdir)
if currentdir not in sys.path:
    sys.path.insert(0, currentdir)

# Customer id and API credentials come from query_sampler/.env (see .env.tpl).
from qs_config import (get_customer_id, create_google_ads_client,
                       QuerySamplerConfigError, QuerySamplerConnectionError)

#importing required module
from db import *

# import db library from the flask app
if __name__ == "__main__":
    # tell the frontend whether the query sampler is set up: it offers query sampler studies only then
    try:
        from qs_config import readiness
        report_service_status("query_sampler", *readiness())
    except Exception as status_error:          # never stop the query sampler for this
        rat_log.warning("Could not report the query sampler status: %s", status_error)

keywords = get_keywords_bg()

if __name__ == "__main__" and keywords:
    # Build the client only when there is work: creating it contacts Google
    # (token refresh), and this script runs every 20 seconds.
    # Check the configuration before any keyword is claimed, so a missing
    # setting or an unreachable Google does not leave keywords stuck in status 2.
    try:
        customer_id = get_customer_id()
        googleads_client = create_google_ads_client(GoogleAdsClient)
    except QuerySamplerConfigError as config_error:
        rat_log.error("Query sampler is not configured: %s", config_error)
        sys.exit(1)
    except QuerySamplerConnectionError as connection_error:
        rat_log.warning("%s The keywords stay queued and are tried again in the next run.", connection_error)
        sys.exit(1)

if keywords:
    for k in keywords:
        rat_log.info("%s", k)
        study_id = k['study_id']
        keyword_id = k['keyword_id']
        status = 0

        if get_keyword_status(keyword_id, status):
            status = 2
            update_keyword_status(status, keyword_id)

    for k in keywords:
        keyword_id = k['keyword_id']
        status = 2
        study_id = k['study_id']


        if get_keyword_status(keyword_id, status):
        
            keyword_texts = [k['keyword']]
            location_ids = [k['region_criterion_id']]
            language_id = k['language_criterion_id']
            page_url = ""           


        # [START generate_keyword_ideas]
            def main(
                client, customer_id, location_ids, language_id, keyword_texts, page_url
            ):
                keyword_plan_idea_service = client.get_service("KeywordPlanIdeaService")
                keyword_competition_level_enum = (
                    client.enums.KeywordPlanCompetitionLevelEnum
                )
                keyword_plan_network = (
                    client.enums.KeywordPlanNetworkEnum.GOOGLE_SEARCH_AND_PARTNERS
                )
                location_rns = map_locations_ids_to_resource_names(client, location_ids)
                language_rn = client.get_service("GoogleAdsService").language_constant_path(
                    language_id
                )

                # Either keywords or a page_url are required to generate keyword ideas
                # so this raises an error if neither are provided.
                if not (keyword_texts or page_url):
                    raise ValueError(
                        "At least one of keywords or page URL is required, "
                        "but neither was specified."
                    )

                # Only one of the fields "url_seed", "keyword_seed", or
                # "keyword_and_url_seed" can be set on the request, depending on whether
                # keywords, a page_url or both were passed to this function.
                request = client.get_type("GenerateKeywordIdeasRequest")
                request.customer_id = customer_id
                request.language = language_rn
                request.geo_target_constants = location_rns
                request.include_adult_keywords = False
                request.keyword_plan_network = keyword_plan_network

                # To generate keyword ideas with only a page_url and no keywords we need
                # to initialize a UrlSeed object with the page_url as the "url" field.
                if not keyword_texts and page_url:
                    request.url_seed.url = page_url

                # To generate keyword ideas with only a list of keywords and no page_url
                # we need to initialize a KeywordSeed object and set the "keywords" field
                # to be a list of StringValue objects.
                if keyword_texts and not page_url:
                    request.keyword_seed.keywords.extend(keyword_texts)

                # To generate keyword ideas using both a list of keywords and a page_url we
                # need to initialize a KeywordAndUrlSeed object, setting both the "url" and
                # "keywords" fields.
                if keyword_texts and page_url:
                    request.keyword_and_url_seed.url = page_url
                    request.keyword_and_url_seed.keywords.extend(keyword_texts)

                keyword_ideas = keyword_plan_idea_service.generate_keyword_ideas(
                    request=request
                )

                clear_keyword_ideas(keyword_id)                

                for idea in keyword_ideas:
                    competition_value = idea.keyword_idea_metrics.competition.name

                    keyword_idea = idea.text

                    avg_monthly_searches = int(idea.keyword_idea_metrics.avg_monthly_searches)

                    competition = competition_value

                    insert_keyword_idea(study_id, keyword_id, keyword_idea, avg_monthly_searches, competition)


                status = 1
                update_keyword_status(status, keyword_id)


            def map_locations_ids_to_resource_names(client, location_ids):
                """Converts a list of location IDs to resource names.

                Args:
                    client: an initialized GoogleAdsClient instance.
                    location_ids: a list of location ID strings.

                Returns:
                    a list of resource name strings using the given location IDs.
                """
                build_resource_name = client.get_service(
                    "GeoTargetConstantService"
                ).geo_target_constant_path
                return [build_resource_name(location_id) for location_id in location_ids]


            if __name__ == "__main__":
                try:
                    main(
                        googleads_client,
                        customer_id,
                        location_ids,
                        language_id,
                        keyword_texts,
                        page_url,
                    )
                except GoogleAdsException as ex:
                    rat_log.error(f'Request with ID "{ex.request_id}" failed with status '
                        f'"{ex.error.code().name}" and includes the following errors:')
                    for error in ex.failure.errors:
                        rat_log.error(f'  Error with message "{error.message}".')
                        if error.location:
                            for field_path_element in error.location.field_path_elements:
                                rat_log.warning(f"    On field: {field_path_element.field_name}")
                    sys.exit(1)
                except Exception as ex:
                    # Usually a network problem (Google not reachable). Put the
                    # keyword back in the queue instead of leaving it in status 2.
                    update_keyword_status(0, keyword_id)
                    rat_log.warning("Keyword ideas for %r failed (%s: %s); the keyword is tried again in the next run.",
                                    k['keyword'], type(ex).__name__, ex)
                    sys.exit(1)
