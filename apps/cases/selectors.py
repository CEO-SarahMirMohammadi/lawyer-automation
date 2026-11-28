from apps.cases.models import Case


def list_lawyer_cases():
    return Case.objects.select_related(
        "client_profile",
        "case_type",
        "stage",
        "outcome",
    )


def get_lawyer_case(case_id):
    return list_lawyer_cases().get(pk=case_id)


def list_client_cases(profile_id):
    return list_lawyer_cases().filter(client_profile_id=profile_id)


def get_client_case(case_id, profile_id):
    return list_client_cases(profile_id).get(pk=case_id)
