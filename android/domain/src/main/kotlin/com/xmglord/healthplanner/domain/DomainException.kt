package com.xmglord.healthplanner.domain

/** The closed set of error codes of docs/03-requirements.md, section 2.1, that these rules use. */
public enum class ErrorCode(public val code: String) {
    INVALID_ARGUMENT("invalid_argument"),
    UNIT_NOT_CONVERTIBLE("unit_not_convertible"),
    OUT_OF_RANGE("out_of_range"),
}

public class DomainException(public val code: ErrorCode, message: String) : Exception(message)

internal fun refuse(code: ErrorCode, message: String): Nothing = throw DomainException(code, message)
