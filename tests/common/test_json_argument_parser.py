import json
import tempfile
from unittest import TestCase
from dnastack.common.json_argument_parser import split_arguments_list, parse_kv_arguments, JsonLike


class TestJsonArgumentParser(TestCase):

    def test_split_arguments_list(self):
        assert split_arguments_list("foo,bar") == ["foo", "bar"]
        assert split_arguments_list(r"foo\,bar,biz") == ["foo,bar", "biz"]
        assert split_arguments_list("foo") == ["foo"]

    def test_extract_arguments_list_keeps_json_literals_with_commas_whole(self):
        assert JsonLike('preset,{"a": 1, "b": [2, 3]},k=v,@f.json,[4, 5]').extract_arguments_list() == (
            ['preset'], ['k=v'], ['{"a": 1, "b": [2, 3]}', '[4, 5]'], ['@f.json'])

    def test_extract_arguments_list_rejects_malformed_json_literals(self):
        for value in ('{"cpu": 4, "memory": "8G"', 'preset,[1, 2'):
            with self.subTest(value=value), self.assertRaisesRegex(ValueError, 'JSON'):
                JsonLike(value).extract_arguments_list()

    def test_extract_arguments_list_keeps_percent_2c_in_json_and_decodes_it_elsewhere(self):
        assert JsonLike(r'{"url": "a%2Cb", "cpu": 4},k=x%2Cy,m=p\,q').extract_arguments_list() == (
            [], ['k=x,y', 'm=p,q'], ['{"url": "a%2Cb", "cpu": 4}'], [])

    def test_extract_arguments_list_rejects_stdin(self):
        with self.assertRaisesRegex(ValueError, 'stdin'):
            JsonLike('-').extract_arguments_list()

    def test_load_simple_content(self):
        assert parse_kv_arguments(["foo=bar"]) == {'foo': 'bar'}
        assert parse_kv_arguments(["foo[bar]=biz"]) == {'foo': {'bar': 'biz'}}
        assert parse_kv_arguments(["foo[0]=biz"]) == {'foo': ['biz']}
        assert parse_kv_arguments(["foo[1]=biz"]) == {'foo': [None, 'biz']}
        assert parse_kv_arguments(["foo[1]=biz", "big=food"]) == {'foo': [None, 'biz'], "big": 'food'}
        assert parse_kv_arguments(["foo[1]=biz", "foo[0]=biz"]) == {'foo': ['biz', 'biz']}

    def test_load_file(self):
        with tempfile.NamedTemporaryFile() as fp:
            fp.write(b"hello world!")
            fp.flush()
            assert parse_kv_arguments([f"foo=@{fp.name}"]) == {'foo': 'hello world!'}

    def test_load_embedded_json(self):
        with tempfile.NamedTemporaryFile() as fp:
            fp.write(f"{json.dumps({'hello':'world!'})}".encode())
            fp.flush()
            assert parse_kv_arguments([f"foo:=@{fp.name}"]) == {'foo': {'hello': 'world!'}}
