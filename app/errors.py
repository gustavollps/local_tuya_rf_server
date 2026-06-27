from http import HTTPStatus


class TuyaServerError(Exception):
    status = HTTPStatus.BAD_REQUEST


class DeviceNotFoundError(TuyaServerError):
    status = HTTPStatus.NOT_FOUND


class BadRequestError(TuyaServerError):
    status = HTTPStatus.BAD_REQUEST


class DeviceCommunicationError(TuyaServerError):
    status = HTTPStatus.BAD_GATEWAY


class DeviceOperationTimeoutError(DeviceCommunicationError):
    pass
