#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <ctype.h>
#include <limits.h>
#include <errno.h>
#include "lexer.h"

static void push(TokenList *tl, int *cap, Token t) {
    if (tl->count >= *cap) {

        if (*cap > INT_MAX / 2) {
            fprintf(stderr, "Lexer error: too many tokens\n");
            freeTokenList(tl);
            exit(1);
        }

        int newCap = *cap * 2;

        if ((size_t)newCap > (size_t)-1 / sizeof(Token)) {
            fprintf(stderr, "Lexer error: allocation size overflow\n");
            freeTokenList(tl);
            exit(1);
        }

        Token *newTokens = realloc(
            tl->tokens, sizeof(Token) * newCap
        );

        if (newTokens == NULL) {
            fprintf(stderr, "Lexer error: memory allocation failed\n");
            freeTokenList(tl);
            exit(1);
        }

        tl->tokens = newTokens;
        *cap = newCap;
    }

    tl->tokens[tl->count++] = t;
}

static int keywordType(const char *s) {
    if (strcmp(s, "if") == 0) return TOK_IF;
    if (strcmp(s, "else") == 0) return TOK_ELSE;
    if (strcmp(s, "while") == 0) return TOK_WHILE;
    if (strcmp(s, "for") == 0) return TOK_FOR;
    if (strcmp(s, "print") == 0) return TOK_PRINT;
    if (strcmp(s, "int") == 0) return TOK_INT;

    return -1;
}

TokenList lex(const char *src) {
    TokenList tl = {NULL, 0};

    int cap = 64;

    tl.tokens = malloc(sizeof(Token) * cap);

    if (tl.tokens == NULL) {
        fprintf(stderr, "Lexer error: memory allocation failed\n");
        exit(1);
    }

    size_t i = 0;
    int line = 1;

    while (src[i] != '\0') {
        char c = src[i];

        if (c == '\n') {
            line++;
            i++;
            continue;
        }

        if (isspace((unsigned char)c)) {
            i++;
            continue;
        }

        /* Single-line comments */
        if (c == '/' && src[i + 1] == '/') {
            while (src[i] != '\0' && src[i] != '\n')
                i++;

            continue;
        }

        /* Numbers */
        if (isdigit((unsigned char)c)) {

            size_t start = i;

            while (isdigit((unsigned char)src[i]))
                i++;

            Token t = {0};
            t.type = TOK_NUM;

            size_t len = i - start;

            if (len >= sizeof(t.text)) {
                fprintf(stderr,
                        "Lexer error: numeric literal too long at line %d\n",
                        line);

                freeTokenList(&tl);
                exit(1);
            }

            memcpy(t.text, src + start, len);
            t.text[len] = '\0';

            errno = 0;

            long value = strtol(t.text, NULL, 10);

            if (errno == ERANGE ||
                value > INT_MAX ||
                value < INT_MIN) {

                fprintf(stderr,
                        "Lexer error: integer out of range at line %d\n",
                        line);

                freeTokenList(&tl);
                exit(1);
            }

            t.ival = (int)value;
            t.line = line;

            push(&tl, &cap, t);
            continue;
        }

        /* Identifiers and keywords */
        if (isalpha((unsigned char)c) || c == '_') {

            size_t start = i;

            while (isalnum((unsigned char)src[i]) ||
                   src[i] == '_')
                i++;

            Token t = {0};

            size_t len = i - start;

            if (len >= sizeof(t.text)) {
                fprintf(stderr,
                        "Lexer error: identifier too long at line %d\n",
                        line);

                freeTokenList(&tl);
                exit(1);
            }

            memcpy(t.text, src + start, len);
            t.text[len] = '\0';

            int kw = keywordType(t.text);

            t.type = (kw != -1) ? (TokenType)kw : TOK_IDENT;
            t.line = line;

            push(&tl, &cap, t);
            continue;
        }

        /* Operators and special symbols */
        Token t = {0};
        t.line = line;

        if (c == '+') {
            t.type = TOK_PLUS;
            strcpy(t.text, "+");
            i++;
        }
        else if (c == '-') {
            t.type = TOK_MINUS;
            strcpy(t.text, "-");
            i++;
        }
        else if (c == '*') {
            t.type = TOK_STAR;
            strcpy(t.text, "*");
            i++;
        }
        else if (c == '/') {
            t.type = TOK_SLASH;
            strcpy(t.text, "/");
            i++;
        }
        else if (c == '%') {
            t.type = TOK_PERCENT;
            strcpy(t.text, "%");
            i++;
        }
        else if (c == ';') {
            t.type = TOK_SEMI;
            strcpy(t.text, ";");
            i++;
        }
        else if (c == '(') {
            t.type = TOK_LPAREN;
            strcpy(t.text, "(");
            i++;
        }
        else if (c == ')') {
            t.type = TOK_RPAREN;
            strcpy(t.text, ")");
            i++;
        }
        else if (c == '{') {
            t.type = TOK_LBRACE;
            strcpy(t.text, "{");
            i++;
        }
        else if (c == '}') {
            t.type = TOK_RBRACE;
            strcpy(t.text, "}");
            i++;
        }
        else if (c == '=' && src[i + 1] == '=') {
            t.type = TOK_EQ;
            strcpy(t.text, "==");
            i += 2;
        }
        else if (c == '=') {
            t.type = TOK_ASSIGN;
            strcpy(t.text, "=");
            i++;
        }
        else if (c == '!' && src[i + 1] == '=') {
            t.type = TOK_NE;
            strcpy(t.text, "!=");
            i += 2;
        }
        else if (c == '!') {
            t.type = TOK_NOT;
            strcpy(t.text, "!");
            i++;
        }
        else if (c == '<' && src[i + 1] == '=') {
            t.type = TOK_LE;
            strcpy(t.text, "<=");
            i += 2;
        }
        else if (c == '<') {
            t.type = TOK_LT;
            strcpy(t.text, "<");
            i++;
        }
        else if (c == '>' && src[i + 1] == '=') {
            t.type = TOK_GE;
            strcpy(t.text, ">=");
            i += 2;
        }
        else if (c == '>') {
            t.type = TOK_GT;
            strcpy(t.text, ">");
            i++;
        }
        else if (c == '&' && src[i + 1] == '&') {
            t.type = TOK_AND;
            strcpy(t.text, "&&");
            i += 2;
        }
        else if (c == '|' && src[i + 1] == '|') {
            t.type = TOK_OR;
            strcpy(t.text, "||");
            i += 2;
        }
        else {
            fprintf(stderr,
                    "Lexer error: unexpected character '%c' at line %d\n",
                    c, line);

            freeTokenList(&tl);
            exit(1);
        }

        push(&tl, &cap, t);
    }

    /* End-of-file token */
    Token eof = {0};

    eof.type = TOK_EOF;
    strcpy(eof.text, "EOF");
    eof.line = line;

    push(&tl, &cap, eof);

    return tl;
}

void freeTokenList(TokenList *tl) {
    free(tl->tokens);
    tl->tokens = NULL;
    tl->count = 0;
}

static const char *typeName(TokenType t) {
    switch (t) {
        case TOK_NUM: return "NUMBER";
        case TOK_IDENT: return "IDENT";
        case TOK_PLUS: return "PLUS";
        case TOK_MINUS: return "MINUS";
        case TOK_STAR: return "STAR";
        case TOK_SLASH: return "SLASH";
        case TOK_PERCENT: return "PERCENT";
        case TOK_ASSIGN: return "ASSIGN";
        case TOK_SEMI: return "SEMI";
        case TOK_LPAREN: return "LPAREN";
        case TOK_RPAREN: return "RPAREN";
        case TOK_LBRACE: return "LBRACE";
        case TOK_RBRACE: return "RBRACE";
        case TOK_LT: return "LT";
        case TOK_GT: return "GT";
        case TOK_LE: return "LE";
        case TOK_GE: return "GE";
        case TOK_EQ: return "EQ";
        case TOK_NE: return "NE";
        case TOK_AND: return "AND";
        case TOK_OR: return "OR";
        case TOK_NOT: return "NOT";
        case TOK_IF: return "IF";
        case TOK_ELSE: return "ELSE";
        case TOK_WHILE: return "WHILE";
        case TOK_FOR: return "FOR";
        case TOK_PRINT: return "PRINT";
        case TOK_INT: return "INT";
        case TOK_EOF: return "EOF";
    }

    return "?";
}

void printTokens(TokenList *tl) {
    for (int i = 0; i < tl->count; i++) {
        Token t = tl->tokens[i];

        printf("  [line %2d] %-8s '%s'\n",
               t.line, typeName(t.type), t.text);
    }
}